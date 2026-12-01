"""Explore the three laboratory files for a future MEASUREMENT transformation.

This script does not write MEASUREMENT.csv, does not edit the STTM, and does not
approve a local code or unit mapping.
"""

from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

from assess_semantics import (
    analyze_code,
    classify_description,
    normalize,
    open_vocabulary_index,
)
from condition_occurrence import read_diagnosis_rows
from person import SOURCE_DIR, is_missing, parse_iso_date, parse_person_id
from vocabulary import _norm_name

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"
EXPLORATION_DIR = PROJECT_ROOT / "data" / "exploration"
REPORT_PATH = PROJECT_ROOT / "documentation" / "measurement_source_assessment.md"

LAB_FILES = [
    {
        "hospital": "Hospital 1",
        "file_name": "laboratorio_hospital1.csv",
        "person_field": "NHC",
        "episode_field": "Episodio",
        "date_field": "FechaExtraccion",
        "time_field": "HoraExtraccion",
        "datetime_field": None,
        "code_field": "codigo_local_lab",
        "description_field": "descripcion_local_lab",
        "result_field": "resultado",
        "unit_field": "Unidades",
        "range_field": "rangoMuestra",
        "flag_field": "Normalidad",
        "request_field": "idPeticionClinica",
        "code_kind": "local",
    },
    {
        "hospital": "Hospital 2",
        "file_name": "laboratorio_hospital2.csv",
        "person_field": "paciente_id",
        "episode_field": "episodio_id",
        "date_field": None,
        "time_field": None,
        "datetime_field": "fecha_hora_extraccion",
        "code_field": "analitica_loinc",
        "description_field": "text_analitica",
        "result_field": "valor_laboratorio",
        "unit_field": "unidad_lab",
        "range_field": None,
        "flag_field": None,
        "request_field": "solicitud_lab_id",
        "code_kind": "loinc",
    },
    {
        "hospital": "Hospital 3",
        "file_name": "laboratorio_hospital3.csv",
        "person_field": "id_px",
        "episode_field": "id_epi",
        "date_field": "fecha_lab",
        "time_field": "hora_lab",
        "datetime_field": None,
        "code_field": "idreflab_local",
        "description_field": None,
        "result_field": "res_lab",
        "unit_field": "uni_lab",
        "range_field": None,
        "flag_field": "fuera_de_rango",
        "request_field": "id_lab",
        "code_kind": "local",
    },
]

# Strings to look up in UCUM. A hit is evidence for review, not an approved map.
UNIT_LOOKUPS = {
    "10^9/L": ["10*9/L"],
    "10^12/L": ["10*12/L"],
    "109/L": ["10*9/L"],
    "1012/L": ["10*12/L"],
    "U/L": ["U/L", "[iU]/L", "[IU]/L"],
    "mEq/L": ["meq/L"],
    "mmHg": ["mm[Hg]"],
    "seg": ["s"],
    "mL/min/1,73m2": ["mL/min/{1.73_m2}"],
    "ml/min/1,73m2": ["mL/min/{1.73_m2}"],
    "fl": ["fL"],
    "g/dl": ["g/dL"],
}

RANGE_PAIR = re.compile(r"^\[\s*([+-]?\d+(?:\.\d+)?)\s*-\s*([+-]?\d+(?:\.\d+)?)\s*\]$")
RESULT_SCIENTIFIC = re.compile(r"^[+-]?\d+(?:[.,]\d+)?[eE][+-]?\d+$")
RESULT_OPERATOR = re.compile(r"^[<>]=?[+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?$")
RESULT_INTEGER = re.compile(r"^[+-]?\d+$")
RESULT_DECIMAL_POINT = re.compile(r"^[+-]?\d+\.\d+$")
RESULT_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+$")
RESULT_GROUPED = re.compile(r"^[+-]?\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?$")


def _self_check_result_classes() -> None:
    expected = {
        "": "missing",
        "NULL": "missing",
        "10": "numeric_integer",
        "6.41": "numeric_decimal_point",
        "6,41": "numeric_decimal_comma",
        "1.2e3": "scientific_notation",
        ">100": "numeric_with_operator",
        "<0.5": "numeric_with_operator",
        "1.234.567": "ambiguous_grouped_number",
        "Positive": "qualitative",
        "1+": "other_unparseable",
    }
    for text, category in expected.items():
        found = classify_result(text)
        if found != category:
            raise RuntimeError(f"{text!r} classified as {found}, expected {category}.")


def classify_result(text: str) -> str:
    """Classify a result string. This does not convert the value."""
    raw = "" if text is None else str(text).strip()
    if raw == "" or raw.upper() == "NULL":
        return "missing"
    compact = raw.replace(" ", "")
    if RESULT_SCIENTIFIC.fullmatch(compact):
        return "scientific_notation"
    if RESULT_OPERATOR.fullmatch(compact):
        return "numeric_with_operator"
    if RESULT_INTEGER.fullmatch(compact):
        return "numeric_integer"
    if RESULT_DECIMAL_POINT.fullmatch(compact):
        return "numeric_decimal_point"
    if RESULT_DECIMAL_COMMA.fullmatch(compact):
        return "numeric_decimal_comma"
    if RESULT_GROUPED.fullmatch(compact) and compact.count(".") + compact.count(",") > 1:
        return "ambiguous_grouped_number"
    if re.search(r"[A-Za-zÀ-ÿ]", raw):
        return "qualitative"
    return "other_unparseable"


def _cell(value) -> str:
    return str(value).replace("|", "/").replace("\n", " ")


def _table(headers: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(value) for value in row) + " |")
    return lines


def _write_csv(name: str, rows: list[dict]) -> None:
    EXPLORATION_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(EXPLORATION_DIR / name, index=False)


def read_lab_rows() -> list[dict]:
    rows = []
    for spec in LAB_FILES:
        frame = pd.read_csv(SOURCE_DIR / spec["file_name"], dtype=str, keep_default_na=False)
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({spec['file_name']}, row {row_number})"
            date_text, clock = _event_clock(record, spec, context)
            description = ""
            if spec["description_field"]:
                description = "" if is_missing(record[spec["description_field"]]) else str(record[spec["description_field"]]).strip()
            rows.append(
                {
                    "hospital": spec["hospital"],
                    "source_file": spec["file_name"],
                    "source_row": row_number,
                    "person_id": parse_person_id(record[spec["person_field"]], context),
                    "episode_id": parse_person_id(record[spec["episode_field"]], f"{context}, episode"),
                    "date_text": date_text,
                    "time_text": clock,
                    "code": "" if is_missing(record[spec["code_field"]]) else str(record[spec["code_field"]]).strip(),
                    "description": description,
                    "result": "" if is_missing(record[spec["result_field"]]) else str(record[spec["result_field"]]).strip(),
                    "unit": "" if is_missing(record[spec["unit_field"]]) else str(record[spec["unit_field"]]).strip(),
                    "range_text": _optional(record, spec["range_field"]),
                    "flag_text": _optional(record, spec["flag_field"]),
                    "request_id": _optional(record, spec["request_field"]),
                    "code_kind": spec["code_kind"],
                    "columns": list(frame.columns),
                }
            )
    return rows


def _optional(record: dict, field: str | None) -> str:
    if not field or is_missing(record.get(field)):
        return ""
    return str(record[field]).strip()


def _event_clock(record: dict, spec: dict, context: str) -> tuple[str, str]:
    if spec["datetime_field"]:
        raw = record[spec["datetime_field"]]
        if is_missing(raw):
            return "", ""
        text = str(raw).strip()
        if " " not in text:
            parsed = parse_iso_date(text, context)
            return ("" if parsed is None else parsed.strftime("%Y-%m-%d")), ""
        date_part, time_part = text.split(" ", 1)
        parsed = parse_iso_date(date_part, context)
        return ("" if parsed is None else parsed.strftime("%Y-%m-%d")), time_part.strip()
    date_text = ""
    if spec["date_field"] and not is_missing(record[spec["date_field"]]):
        parsed = parse_iso_date(record[spec["date_field"]], context)
        date_text = "" if parsed is None else parsed.strftime("%Y-%m-%d")
    clock = "" if not spec["time_field"] or is_missing(record[spec["time_field"]]) else str(record[spec["time_field"]]).strip()
    return date_text, clock


def _load_person_dates() -> dict[int, str]:
    frame = pd.read_csv(OUTPUT_DIR / "PERSON.csv", dtype=str, keep_default_na=False)
    dates = {}
    for row in frame.itertuples(index=False):
        text = str(row.birth_datetime)[:10]
        dates[int(row.person_id)] = text
    return dates


def _load_deaths() -> dict[int, tuple[str, str]]:
    frame = pd.read_csv(OUTPUT_DIR / "DEATH.csv", dtype=str, keep_default_na=False)
    deaths = {}
    for row in frame.itertuples(index=False):
        clock = "" if not str(row.death_datetime) else str(row.death_datetime)[11:19]
        deaths[int(row.person_id)] = (str(row.death_date), clock)
    return deaths


def _load_visits() -> dict[int, tuple[int, str, str]]:
    frame = pd.read_csv(OUTPUT_DIR / "VISIT_OCCURRENCE.csv", dtype=str, keep_default_na=False)
    visits = {}
    for row in frame.itertuples(index=False):
        visits[int(row.visit_occurrence_id)] = (int(row.person_id), str(row.visit_start_date), str(row.visit_end_date))
    return visits


def _after_death(date_text: str, clock: str, death: tuple[str, str]) -> bool:
    death_date, death_clock = death
    if clock and death_clock:
        return f"{date_text} {clock}" > f"{death_date} {death_clock}"
    return date_text > death_date


def structural_report(rows: list[dict], births: dict, deaths: dict, visits: dict) -> dict:
    by_hospital = Counter(row["hospital"] for row in rows)
    missing = Counter()
    outside_visit = Counter()
    person_mismatch = Counter()
    unknown_person = Counter()
    unknown_visit = Counter()
    before_birth = Counter()
    after_death = Counter()
    undated = Counter()
    for row in rows:
        hospital = row["hospital"]
        applicable = ["code", "result", "unit", "request_id", "date_text", "time_text"]
        if hospital != "Hospital 3":
            applicable.append("description")
        if hospital == "Hospital 1":
            applicable.extend(["range_text", "flag_text"])
        if hospital == "Hospital 3":
            applicable.append("flag_text")
        for field in applicable:
            if row[field] == "":
                missing[(hospital, field)] += 1
        if not row["date_text"]:
            undated[hospital] += 1
            continue
        if row["person_id"] not in births:
            unknown_person[hospital] += 1
        elif row["date_text"] < births[row["person_id"]]:
            before_birth[hospital] += 1
        death = deaths.get(row["person_id"])
        if death is not None and _after_death(row["date_text"], row["time_text"], death):
            after_death[hospital] += 1
        visit = visits.get(row["episode_id"])
        if visit is None:
            unknown_visit[hospital] += 1
        else:
            owner, start, end = visit
            if owner != row["person_id"]:
                person_mismatch[hospital] += 1
            elif row["date_text"] < start or row["date_text"] > end:
                outside_visit[hospital] += 1
    return {
        "by_hospital": by_hospital,
        "missing": missing,
        "undated": undated,
        "unknown_person": unknown_person,
        "unknown_visit": unknown_visit,
        "person_mismatch": person_mismatch,
        "outside_visit": outside_visit,
        "before_birth": before_birth,
        "after_death": after_death,
    }


def result_inventory(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    counts = Counter()
    examples = defaultdict(Counter)
    for row in rows:
        category = classify_result(row["result"])
        counts[(row["hospital"], category)] += 1
        if row["result"] != "":
            examples[(row["hospital"], category)][row["result"]] += 1
    count_rows = [
        {"hospital": hospital, "category": category, "row_count": count}
        for (hospital, category), count in sorted(counts.items())
    ]
    example_rows = []
    for key, counter in sorted(examples.items()):
        for example, count in counter.most_common(8):
            example_rows.append(
                {"hospital": key[0], "category": key[1], "example": example, "example_count": count}
            )
    return count_rows, example_rows


def range_and_flags(rows: list[dict]) -> tuple[list[dict], list[dict], dict]:
    shapes = Counter()
    safe_pairs = 0
    unsafe_ranges = 0
    present_ranges = 0
    flag_counts = Counter()
    for row in rows:
        if row["flag_text"]:
            flag_counts[(row["hospital"], row["flag_text"])] += 1
        elif row["hospital"] != "Hospital 2" and row["flag_text"] == "":
            flag_counts[(row["hospital"], "(empty)")] += 1
        if row["hospital"] != "Hospital 1":
            continue
        if not row["range_text"]:
            shapes["(empty)"] += 1
            continue
        present_ranges += 1
        shape = re.sub(r"[+-]?\d+(?:[.,]\d+)?", "N", row["range_text"])
        shapes[shape] += 1
        if RANGE_PAIR.fullmatch(row["range_text"]):
            safe_pairs += 1
        else:
            unsafe_ranges += 1
    shape_rows = [{"shape": shape, "row_count": count} for shape, count in shapes.most_common()]
    flag_rows = [
        {"hospital": hospital, "flag_value": value, "row_count": count}
        for (hospital, value), count in sorted(flag_counts.items())
    ]
    return shape_rows, flag_rows, {"present": present_ranges, "safe_pairs": safe_pairs, "unsafe": unsafe_ranges}


def exact_duplicates(rows: list[dict]) -> list[dict]:
    hospital_rows = [row for row in rows if row["hospital"] == "Hospital 2"]
    frame = pd.DataFrame(hospital_rows)
    keys = ["person_id", "episode_id", "code", "description", "date_text", "time_text", "result", "unit", "request_id"]
    duplicated = frame.duplicated(keys, keep=False)
    groups = []
    if not duplicated.any():
        return groups
    grouped = frame.loc[duplicated].groupby(keys, dropna=False)
    for index, (key, group) in enumerate(grouped, start=1):
        groups.append(
            {
                "group_id": index,
                "copies": len(group),
                "source_rows": "; ".join(str(value) for value in group["source_row"].tolist()),
                "person_id": key[0],
                "episode_id": key[1],
                "loinc": key[2],
                "description": key[3],
                "date_text": key[4],
                "time_text": key[5],
                "result": key[6],
                "unit": key[7],
                "request_id": key[8],
            }
        )
    return groups


def open_lab_index(rows: list[dict]):
    diagnosis_keys = {
        (row["vocabulary_id"], row["diagnosis_code"])
        for row in read_diagnosis_rows()
        if row["vocabulary_id"] and row["diagnosis_code"]
    }
    loinc_codes = {row["code"] for row in rows if row["code_kind"] == "loinc" and row["code"]}
    local_codes = {row["code"] for row in rows if row["code_kind"] == "local" and row["code"]}
    names = {row["description"] for row in rows if row["description"]}
    print(f"LOINC codes: {len(loinc_codes)}; local codes: {len(local_codes)}; descriptions: {len(names)}", flush=True)
    return open_vocabulary_index(
        keys=diagnosis_keys | {("LOINC", code) for code in loinc_codes},
        any_codes=local_codes,
        exact_names=names,
        keep_vocabularies={"UCUM"},
        name_vocabularies={"LOINC", "SNOMED"},
    )


def loinc_review(rows: list[dict], store) -> list[dict]:
    codes = sorted({row["code"] for row in rows if row["code_kind"] == "loinc" and row["code"]})
    analyses = {code: analyze_code(store, "LOINC", code, "Measurement") for code in codes}
    other_names = defaultdict(set)
    for code, analysis in analyses.items():
        for concept in analysis["concepts"]:
            other_names[normalize(concept.concept_name)].add(("LOINC", code))
            for synonym, _language in store.synonyms(concept.concept_id):
                other_names[normalize(synonym)].add(("LOINC", code))
    status_counts = Counter()
    for row in rows:
        if row["code_kind"] != "loinc" or not row["code"]:
            continue
        analysis = analyses[row["code"]]
        texts = []
        for concept in analysis["concepts"]:
            texts.append(concept.concept_name)
            texts.extend(synonym for synonym, _language in store.synonyms(concept.concept_id))
        status, _detail = classify_description(row["description"], texts, other_names, ("LOINC", row["code"]))
        status_counts[(row["code"], status)] += 1
    review = []
    for code in codes:
        analysis = analyses[code]
        verified = [concept for concept in analysis["verified"] if concept.domain_id == "Measurement"]
        review.append(
            {
                "loinc": code,
                "row_count": sum(1 for row in rows if row["code"] == code and row["hospital"] == "Hospital 2"),
                "disposition": analysis["disposition"],
                "measurement_target_count": len(verified),
                "target_concept_ids": "; ".join(str(concept.concept_id) for concept in verified),
                "target_names": "; ".join(concept.concept_name for concept in verified),
                "description_status_counts": "; ".join(
                    f"{status} {count}" for (coded, status), count in sorted(status_counts.items()) if coded == code
                ),
            }
        )
    return review


def local_code_inventory(rows: list[dict], store) -> list[dict]:
    grouped = defaultdict(list)
    for row in rows:
        if row["code_kind"] != "local":
            continue
        grouped[(row["hospital"], row["code"])].append(row)
    inventory = []
    for (hospital, code), group in sorted(grouped.items()):
        descriptions = sorted({row["description"] for row in group if row["description"]})
        units = sorted({row["unit"] for row in group if row["unit"]})
        hits = []
        for description in descriptions:
            key = _norm_name(description)
            for concept in store.name_hits.get(key, []):
                hits.append(("name", concept))
            for concept_id, synonym in store.synonym_name_hits.get(key, []):
                concept = store.concept(concept_id)
                if concept is not None:
                    hits.append((f"synonym:{synonym}", concept))
        measurement_hits = [
            (kind, concept)
            for kind, concept in hits
            if concept.domain_id == "Measurement" and concept.is_standard()
        ]
        other_hits = [item for item in hits if item not in measurement_hits]
        distinct_descriptions, encoding_variants = _clinical_descriptions(descriptions)
        if not measurement_hits:
            status = "no_official_name_match"
        elif len({concept.concept_id for _kind, concept in measurement_hits}) == 1:
            status = "single_name_candidate_not_approved"
        else:
            status = "several_name_candidates_not_approved"
        shown = []
        for kind, concept in measurement_hits[:4]:
            shown.append(f"{kind} {concept.vocabulary_id} {concept.concept_code} ({concept.concept_id}) {concept.concept_name}")
        code_hits = store.concepts_by_code_any_vocabulary(code)
        code_hit_text = "; ".join(
            f"{concept.vocabulary_id} {concept.concept_id} {concept.domain_id} standard={concept.standard_concept or '-'} invalid={concept.invalid_reason or '-'}"
            for concept in code_hits[:4]
        )
        inventory.append(
            {
                "hospital": hospital,
                "local_code": code,
                "row_count": len(group),
                "description_count": len(distinct_descriptions),
                "stored_description_count": len(descriptions),
                "encoding_variants": encoding_variants,
                "descriptions": " | ".join(distinct_descriptions),
                "unit_count": len(units),
                "units": " | ".join(units),
                "name_status": status,
                "name_candidates": "; ".join(shown),
                "non_measurement_name_hits": len(other_hits),
                "code_string_hits": code_hit_text,
            }
        )
    return inventory


def _same_text_different_encoding(left: str, right: str) -> bool:
    """True when one string is the UTF-8 text of the other read as Latin-1."""
    for source, target in ((left, right), (right, left)):
        try:
            if source.encode("latin-1").decode("utf-8") == target:
                return True
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return False


def _clinical_descriptions(descriptions: list[str]) -> tuple[list[str], int]:
    """Collapse strings that differ only by a stored encoding error."""
    kept = []
    variants = 0
    for description in descriptions:
        if any(_same_text_different_encoding(description, existing) for existing in kept):
            variants += 1
            continue
        kept.append(description)
    return kept, variants


def shared_code_comparison(rows: list[dict]) -> list[dict]:
    """Compare local code strings that occur in more than one hospital. This is not a crosswalk."""
    by_code = defaultdict(lambda: defaultdict(set))
    counts = Counter()
    for row in rows:
        if row["code_kind"] != "local" or not row["code"]:
            continue
        by_code[row["code"]][row["hospital"]].add(row["unit"])
        counts[(row["code"], row["hospital"])] += 1
    compared = []
    for code, hospitals in sorted(by_code.items()):
        if len(hospitals) < 2:
            continue
        unit_sets = {hospital: units for hospital, units in hospitals.items()}
        compared.append(
            {
                "local_code": code,
                "hospitals": "; ".join(sorted(hospitals)),
                "row_counts": "; ".join(f"{hospital} {counts[(code, hospital)]}" for hospital in sorted(hospitals)),
                "units": "; ".join(f"{hospital}: {' | '.join(sorted(units)) or '(empty)'}" for hospital, units in sorted(unit_sets.items())),
                "same_unit_text": len({tuple(sorted(units)) for units in unit_sets.values()}) == 1,
            }
        )
    return compared


def unit_inventory(rows: list[dict], store) -> list[dict]:
    counts = Counter((row["hospital"], row["unit"]) for row in rows)
    case_index = defaultdict(list)
    for (vocabulary_id, concept_code), concepts in store._by_vocab_code.items():
        if vocabulary_id == "UCUM":
            case_index[concept_code.casefold()].extend(concepts)
    inventory = []
    for (hospital, unit), row_count in sorted(counts.items()):
        if not unit:
            inventory.append(_unit_row(hospital, "", row_count, "missing", "", "", "", "", "no unit text", "unresolved"))
            continue
        exact = [concept for concept in store.concepts_by_code("UCUM", unit) if concept.is_current()]
        standard_exact = [concept for concept in exact if concept.is_standard() and concept.domain_id == "Unit"]
        if len(standard_exact) == 1:
            concept = standard_exact[0]
            inventory.append(
                _unit_row(
                    hospital,
                    unit,
                    row_count,
                    "exact",
                    concept.concept_code,
                    concept.concept_id,
                    concept.standard_concept,
                    "current",
                    "The source text is the UCUM concept_code.",
                    "exact",
                )
            )
            continue
        if len(exact) > 1 or (exact and not standard_exact):
            shown = "; ".join(f"{concept.concept_id} {concept.concept_code} {concept.standard_concept or '-'}" for concept in exact[:4])
            inventory.append(
                _unit_row(hospital, unit, row_count, "exact_not_unique", "", "", "", "current", shown, "unresolved")
            )
            continue
        variants = [
            concept
            for concept in case_index.get(unit.casefold(), [])
            if concept.concept_code != unit and concept.is_current() and concept.is_standard()
        ]
        lookups = []
        for candidate in UNIT_LOOKUPS.get(unit, []):
            found = [concept for concept in store.concepts_by_code("UCUM", candidate) if concept.is_current()]
            lookups.extend(found)
        if len(variants) == 1 and not lookups:
            concept = variants[0]
            inventory.append(
                _unit_row(
                    hospital,
                    unit,
                    row_count,
                    "case_differs",
                    concept.concept_code,
                    concept.concept_id,
                    concept.standard_concept,
                    "current",
                    "Only the letter case differs. UCUM is case-sensitive, so this is not used as a map.",
                    "case_variant_not_used",
                )
            )
            continue
        if lookups and all(concept.concept_code.casefold() == unit.casefold() for concept in lookups):
            concept = lookups[0]
            inventory.append(
                _unit_row(
                    hospital,
                    unit,
                    row_count,
                    "case_differs",
                    concept.concept_code,
                    concept.concept_id,
                    concept.standard_concept,
                    "current",
                    "Only the letter case differs. UCUM is case-sensitive, so this is not used as a map.",
                    "case_variant_not_used",
                )
            )
            continue
        if lookups:
            shown = "; ".join(
                f"{concept.concept_code} concept_id {concept.concept_id} standard={concept.standard_concept or '-'} domain={concept.domain_id}"
                for concept in lookups[:4]
            )
            inventory.append(
                _unit_row(
                    hospital,
                    unit,
                    row_count,
                    "lookup_not_approved",
                    "",
                    "",
                    "",
                    "see evidence",
                    f"Candidate UCUM text exists in the package and is not approved: {shown}",
                    "candidate_unresolved",
                )
            )
            continue
        inventory.append(
            _unit_row(
                hospital,
                unit,
                row_count,
                "not_found",
                "",
                "",
                "",
                "",
                "No current UCUM concept_code equals this text, and no reviewed candidate was found.",
                "unresolved",
            )
        )
    return inventory


def _unit_row(hospital, unit, row_count, match, candidate, concept_id, standard, validity, evidence, confidence) -> dict:
    return {
        "hospital": hospital,
        "unit_text": unit,
        "row_count": row_count,
        "ucum_match": match,
        "candidate_ucum": candidate,
        "concept_id": concept_id,
        "standard_concept": standard,
        "validity": validity,
        "evidence": evidence,
        "confidence": confidence,
    }


def diagnosis_measurement_targets(store) -> list[dict]:
    lineage_path = OUTPUT_DIR / "diagnosis_lineage.csv"
    lineage = pd.read_csv(lineage_path, dtype=str, keep_default_na=False)
    selected = lineage.loc[lineage["target_domain"] == "Measurement"].copy()
    if selected.empty:
        return []
    concept_ids = {int(value) for value in selected["target_concept_id"] if value.isdigit()}
    store.index_concept_ids(concept_ids)
    rows = []
    grouped = selected.groupby(["target_concept_id", "mapping_relationship", "hospital"], dropna=False)
    for (concept_id, relationship, hospital), group in grouped:
        concept = store.concept(int(concept_id)) if str(concept_id).isdigit() else None
        rows.append(
            {
                "hospital": hospital,
                "target_concept_id": concept_id,
                "relationship": relationship,
                "source_rows": len(group),
                "concept_name": "" if concept is None else concept.concept_name,
                "vocabulary_id": "" if concept is None else concept.vocabulary_id,
                "concept_code": "" if concept is None else concept.concept_code,
                "standard_concept": "" if concept is None else concept.standard_concept,
                "domain_id": "" if concept is None else concept.domain_id,
            }
        )
    return rows


def shared_evidence(rows: list[dict]) -> dict:
    h1 = {row["code"] for row in rows if row["hospital"] == "Hospital 1" and row["code"]}
    h3 = {row["code"] for row in rows if row["hospital"] == "Hospital 3" and row["code"]}
    h1_names = {normalize(row["description"]) for row in rows if row["hospital"] == "Hospital 1" and row["description"]}
    h2_names = {normalize(row["description"]) for row in rows if row["hospital"] == "Hospital 2" and row["description"]}
    return {
        "shared_local_codes": sorted(h1 & h3),
        "shared_descriptions": sorted(name for name in h1_names & h2_names if name),
    }


def write_report(context: dict) -> None:
    rows = context["rows"]
    structure = context["structure"]
    result_counts = context["result_counts"]
    result_examples = context["result_examples"]
    shapes = context["shapes"]
    flags = context["flags"]
    range_summary = context["range_summary"]
    duplicates = context["duplicates"]
    loinc = context["loinc"]
    local_codes = context["local_codes"]
    units = context["units"]
    diagnosis_targets = context["diagnosis_targets"]
    shared = context["shared"]
    lines = [
        "# Evaluación de fuentes para MEASUREMENT",
        "",
        "Exploración de los tres archivos de laboratorio. No se ha creado `MEASUREMENT.csv`, no se ha añadido la hoja MEASUREMENT al STTM y no se ha aprobado ningún mapeo local. `measurement_concept_id` 0 queda como posibilidad posterior para un código sin significado verificable; no se asigna en esta exploración.",
        "",
        "Referencia: OMOP CDM v5.4, tabla MEASUREMENT, https://ohdsi.github.io/CommonDataModel/cdm54.html#measurement.",
        "",
        "El convenio del CDM dice que solo entran en MEASUREMENT los registros cuyo valor fuente mapea a un concepto del dominio Measurement. Un resultado ausente puede conservarse como evidencia de que la prueba se realizó. Esta exploración no decide todavía qué filas locales se cargarán.",
        "",
        "## 1. Estructura",
        "",
        f"Registros leídos: {len(rows)}.",
        "",
    ]
    lines.extend(
        _table(
            ["Hospital", "Archivo", "Filas", "Columnas"],
            [
                ["Hospital 1", "laboratorio_hospital1.csv", structure["by_hospital"]["Hospital 1"], "NHC, Episodio, FechaExtraccion, HoraExtraccion, codigo_local_lab, descripcion_local_lab, resultado, Unidades, rangoMuestra, Normalidad, idPeticionClinica"],
                ["Hospital 2", "laboratorio_hospital2.csv", structure["by_hospital"]["Hospital 2"], "paciente_id, solicitud_lab_id, episodio_id, analitica_loinc, text_analitica, fecha_hora_extraccion, valor_laboratorio, unidad_lab"],
                ["Hospital 3", "laboratorio_hospital3.csv", structure["by_hospital"]["Hospital 3"], "id_lab, id_px, id_epi, idreflab_local, fecha_lab, hora_lab, res_lab, uni_lab, fuera_de_rango"],
            ],
        )
    )
    lines.extend(["", "Identificadores observados:", ""])
    lines.extend(
        _table(
            ["Hospital", "Paciente", "Episodio", "Código", "Petición"],
            [
                ["Hospital 1", "NHC", "Episodio", "codigo_local_lab", "idPeticionClinica, repetido en varias filas de la misma extracción"],
                ["Hospital 2", "paciente_id", "episodio_id", "analitica_loinc", "solicitud_lab_id, repetido en varias filas"],
                ["Hospital 3", "id_px", "id_epi", "idreflab_local", "id_lab, repetido en varias filas; no es un identificador de fila"],
            ],
        )
    )
    lines.extend(["", "Integridad frente a PERSON, DEATH y VISIT_OCCURRENCE ya generados:", ""])
    integrity_rows = []
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        integrity_rows.append(
            [
                hospital,
                structure["undated"][hospital],
                structure["unknown_person"][hospital],
                structure["unknown_visit"][hospital],
                structure["person_mismatch"][hospital],
                structure["outside_visit"][hospital],
                structure["before_birth"][hospital],
                structure["after_death"][hospital],
            ]
        )
    lines.extend(
        _table(
            ["Hospital", "Sin fecha", "Paciente ausente", "Episodio ausente", "Paciente distinto", "Fecha fuera de la visita", "Antes del nacimiento", "Después de la muerte"],
            integrity_rows,
        )
    )
    lines.extend(
        [
            "",
            "Una fecha fuera de la visita o posterior a la muerte se conserva en el recuento. No se elimina la fila.",
            "",
            "Celdas vacías o con el texto NULL, por hospital y campo. Hospital 3 no tiene columna de descripción. Hospital 2 no tiene rango ni indicador de anormalidad.",
            "",
        ]
    )
    missing_rows = [
        [hospital, field, count]
        for (hospital, field), count in sorted(structure["missing"].items())
        if count
    ]
    lines.extend(_table(["Hospital", "Campo", "Celdas vacías"], missing_rows[:40]))
    lines.extend(["", "## 2. Duplicados exactos de Hospital 2", ""])
    lines.append(
        f"Grupos de filas idénticas en paciente, episodio, LOINC, descripción, fecha, hora, resultado, unidad y solicitud: {len(duplicates)}. "
        f"Filas implicadas: {sum(item['copies'] for item in duplicates)}. No se ha eliminado ninguna."
    )
    if duplicates:
        lines.extend(["", *_table(
            ["Grupo", "Copias", "Filas fuente", "Paciente", "Episodio", "LOINC", "Resultado", "Unidad"],
            [
                [item["group_id"], item["copies"], item["source_rows"], item["person_id"], item["episode_id"], item["loinc"], item["result"], item["unit"]]
                for item in duplicates[:20]
            ],
        )])
    lines.extend(["", "## 3. Formatos de resultado", ""])
    lines.append("Las categorías describen el texto. Un separador único no se interpreta como separador de miles. No se convierte una coma decimal ni un resultado cualitativo en número.")
    lines.extend(["", *_table(
        ["Hospital", "Categoría", "Filas"],
        [[item["hospital"], item["category"], item["row_count"]] for item in result_counts],
    )])
    lines.extend(["", "Ejemplos reales, hasta ocho valores distintos por categoría:", ""])
    lines.extend(_table(
        ["Hospital", "Categoría", "Ejemplo", "Filas del ejemplo"],
        [[item["hospital"], item["category"], item["example"], item["example_count"]] for item in result_examples],
    ))
    lines.extend(
        [
            "",
            "Propuesta de representación, todavía sin aplicar:",
            "",
            "- Entero o decimal con punto: candidato a `value_as_number`, con el texto original en `value_source_value`.",
            "- Decimal con coma: no se convierte. Se conserva en `value_source_value` hasta una revisión explícita.",
            "- Notación científica: se reconoce, no se convierte en esta exploración.",
            "- Número con operador (`>`, `<`, `>=`, `<=`): el operador iría a `operator_concept_id` y la magnitud a `value_as_number` solo después de localizar el concepto operador en Athena. No se asigna ese concepto aquí. El texto completo queda en `value_source_value`.",
            "- Resultado cualitativo: no se convierte en número. Sin un concepto estándar verificado, `value_as_concept_id` queda vacío o 0 y el texto queda en `value_source_value`.",
            "- Resultado ausente: las columnas de valor quedan vacías. El CDM permite guardar la prueba sin resultado.",
            "- Formato no interpretable: solo `value_source_value`.",
            "",
            "## 4. Rangos e indicadores",
            "",
            f"Hospital 1, `rangoMuestra` con texto: {range_summary['present']}. Pares `[ número - número ]` con punto decimal, interpretables como `range_low` y `range_high`: {range_summary['safe_pairs']}. Otras formas, no interpretadas: {range_summary['unsafe']}.",
            "",
            "No se ha inventado ningún rango. Una forma distinta del par entre corchetes no se parte en límites.",
            "",
        ]
    )
    lines.extend(_table(["Forma de rangoMuestra", "Filas"], [[item["shape"], item["row_count"]] for item in shapes[:25]]))
    lines.extend(["", "Valores de `Normalidad` (Hospital 1) y `fuera_de_rango` (Hospital 3). No se mapean a un concepto.", ""])
    lines.extend(_table(["Hospital", "Valor", "Filas"], [[item["hospital"], item["flag_value"], item["row_count"]] for item in flags]))
    lines.extend(["", "## 5. Códigos", ""])
    dispositions = Counter(item["disposition"] for item in loinc)
    single = sum(1 for item in loinc if item["measurement_target_count"] == 1 and item["disposition"] == "SINGLE_MEASUREMENT_TARGET")
    lines.append(f"Hospital 2, códigos LOINC distintos: {len(loinc)}. Con un único destino Measurement estándar vigente: {single}.")
    lines.extend(["", *_table(["Disposición", "Códigos"], [[name, count] for name, count in sorted(dispositions.items())])])
    mismatches = [
        item for item in loinc
        if "possible_semantic_mismatch" in item["description_status_counts"] or item["measurement_target_count"] != 1
    ]
    lines.extend(["", "Códigos LOINC cuya descripción no queda en un único destino Measurement, o con una descripción marcada como posible discordancia:", ""])
    if mismatches:
        lines.extend(_table(
            ["LOINC", "Filas", "Disposición", "Destinos", "Estados de descripción"],
            [[item["loinc"], item["row_count"], item["disposition"], item["measurement_target_count"], item["description_status_counts"]] for item in mismatches],
        ))
    else:
        lines.append("Ninguno. El detalle de cada código está en `data/exploration/measurement_loinc_review.csv`.")
    h1 = [item for item in local_codes if item["hospital"] == "Hospital 1"]
    h3 = [item for item in local_codes if item["hospital"] == "Hospital 3"]
    lines.extend(
        [
            "",
            f"Hospital 1, códigos locales distintos: {len(h1)}. Códigos con más de una descripción clínica: {sum(1 for item in h1 if item['description_count'] > 1)}. Códigos con más de una unidad: {sum(1 for item in h1 if item['unit_count'] > 1)}. Códigos con una variante de codificación del mismo texto: {sum(1 for item in h1 if item['encoding_variants'])}.",
            f"Descripciones de Hospital 1 usadas por más de un código: {sum(1 for _description, codes in _shared_descriptions(h1).items() if len(codes) > 1)}.",
            f"Candidatos por nombre oficial o sinónimo, no aprobados: {sum(1 for item in h1 if item['name_status'] != 'no_official_name_match')}.",
            "Un parecido de nombre no aprueba el mapeo. La comparación de componente, muestra, propiedad, método y unidad solo procede cuando el código LOINC ya está identificado. En Hospital 1 el código es local.",
            "",
        ]
    )
    named = [item for item in h1 if item["name_status"] != "no_official_name_match"]
    if named:
        lines.extend(_table(
            ["Código", "Filas", "Estado", "Candidatos"],
            [[item["local_code"], item["row_count"], item["name_status"], item["name_candidates"]] for item in named[:30]],
        ))
    else:
        lines.append("Ninguna descripción de Hospital 1 coincide con un nombre estándar o un sinónimo indexado de LOINC o SNOMED.")
    contradictory = [item for item in h1 if item["description_count"] > 1]
    lines.extend(
        [
            "",
            "Algunas filas guardan el mismo texto catalán con los bytes UTF-8 leídos como Latin-1. Por ejemplo, `Leucòcits` y la forma corrupta que contiene U+00C3 U+00B2. Esa diferencia no se cuenta como otra descripción clínica y no se corrige en el archivo fuente. Las tres parejas que quedan están cortadas a 30 caracteres: en la forma corrupta el acento ocupa dos caracteres y se pierde la última letra. No son dos pruebas distintas.",
            "",
            "Códigos de Hospital 1 con más de una descripción clínica:",
            "",
        ]
    )
    if contradictory:
        lines.extend(_table(
            ["Código", "Descripciones", "Unidades", "Filas"],
            [[item["local_code"], item["descriptions"], item["units"], item["row_count"]] for item in contradictory[:30]],
        ))
    else:
        lines.append("Ninguno.")
    several_units = [item for item in h1 if item["unit_count"] > 1]
    lines.extend(["", "Códigos de Hospital 1 con más de un texto de unidad. Las dos grafías `10^9/L` y `109/L` no se unifican.", ""])
    if several_units:
        lines.extend(_table(
            ["Código", "Unidades", "Filas"],
            [[item["local_code"], item["units"], item["row_count"]] for item in several_units[:20]],
        ))
    code_hits = [item for item in local_codes if item["code_string_hits"]]
    lines.extend(["", f"Códigos locales cuyo texto coincide con algún `concept_code` del índice: {len(code_hits)}. Esa coincidencia no se aprueba como mapeo.", ""])
    if code_hits:
        lines.extend(_table(
            ["Hospital", "Código", "Filas", "Coincidencias"],
            [[item["hospital"], item["local_code"], item["row_count"], item["code_string_hits"]] for item in code_hits[:20]],
        ))
    lines.extend(
        [
            "",
            f"Hospital 3, códigos locales distintos: {len(h3)}. No hay descripción. El texto del código coincide con Hospital 1 en {len(context['shared_codes'])} códigos.",
            "La coincidencia es solo el texto del identificador. No hay documentación ni descripción en Hospital 3 que confirme que sea la misma prueba. No se aprueba un cruce entre hospitales. La unidad se muestra como dato, no como prueba de identidad.",
            f"Descripciones normalizadas presentes a la vez en Hospital 1 y Hospital 2: {len(shared['shared_descriptions'])}. Tampoco se usan como mapeo.",
            "",
        ]
    )
    shared_codes = context["shared_codes"]
    same_unit = sum(1 for item in shared_codes if item["same_unit_text"])
    lines.append(f"De esos {len(shared_codes)} códigos, {same_unit} tienen el mismo conjunto de textos de unidad en los dos hospitales y {len(shared_codes) - same_unit} no.")
    lines.extend(["", *_table(
        ["Código", "Filas", "Unidades", "Misma unidad"],
        [[item["local_code"], item["row_counts"], item["units"], "sí" if item["same_unit_text"] else "no"] for item in shared_codes[:15]],
    )])
    lines.append("")
    lines.append("La tabla completa está en `data/exploration/measurement_shared_local_codes.csv`.")
    lines.extend(
        [
            "",
            "## 6. Unidades",
            "",
            "La coincidencia UCUM respeta las mayúsculas. Una variante de mayúsculas no se usa como mapa. Los candidatos de la columna de evidencia se han buscado en el paquete y quedan sin aprobar. No se convierten cantidades.",
            "",
        ]
    )
    lines.extend(_table(
        ["Hospital", "Unidad", "Filas", "Resultado", "Confianza", "Evidencia"],
        [[item["hospital"], item["unit_text"] or "(vacía)", item["row_count"], item["ucum_match"], item["confidence"], item["evidence"]] for item in units],
    ))
    lines.extend(["", "## 7. Destinos Measurement del linaje de diagnósticos", ""])
    lines.append(
        f"Filas de `diagnosis_lineage.csv` con dominio de destino Measurement, agrupadas: {len(diagnosis_targets)}. "
        "Proceden de códigos de diagnóstico, no de los archivos de laboratorio, y no tienen un resultado numérico de laboratorio."
    )
    lines.append("Recomendación: no incorporarlas a MEASUREMENT en este paso. Permanecen en el linaje de diagnósticos. Cargarlas mezclaría un código diagnóstico con una prueba de laboratorio.")
    if diagnosis_targets:
        lines.extend(["", *_table(
            ["Hospital", "Concepto", "Relación", "Filas", "Nombre", "Estándar"],
            [
                [item["hospital"], item["target_concept_id"], item["relationship"], item["source_rows"], item["concept_name"], item["standard_concept"]]
                for item in diagnosis_targets[:40]
            ],
        )])
    lines.extend(
        [
            "",
            "## 8. Propuesta de campos, sin implementar",
            "",
            "`measurement_type_concept_id` se propone como 0. No hay documentación de si la prueba viene de una historia clínica, una reclamación o un registro, y no se asignan esos conceptos.",
            "",
            "Los identificadores propuestos serían consecutivos y reproducibles: ordenar por hospital, fila fuente y concepto de destino, y numerar desde 1. Un archivo `measurement_lineage.csv` conservaría hospital, archivo, fila, paciente, episodio, petición, código, descripción, resultado, unidad, rango, indicador, fecha, hora, concepto fuente, concepto destino y el motivo de exclusión. No se crea ese archivo ahora.",
            "",
        ]
    )
    proposal = [
        ["measurement_id", "Derivado", "Identificador reproducible descrito arriba."],
        ["person_id", "Directo", "NHC, paciente_id o id_px, ya usados en PERSON."],
        ["measurement_concept_id", "Vocabulario", "Destino Measurement estándar vigente. 0 solo si más adelante se acepta cargar un código no identificable."],
        ["measurement_date", "Directo", "Fecha de extracción original. No se inventa."],
        ["measurement_datetime", "Directo", "Fecha y hora originales cuando hay hora, incluida 00:00:00 si consta. Si no hay hora, vacío."],
        ["measurement_time", "No usado", "El CDM lo conserva por compatibilidad y lo marca como futuro campo en desuso. La hora queda en measurement_datetime."],
        ["measurement_type_concept_id", "Sin información", "0. Procedencia no documentada."],
        ["operator_concept_id", "Derivado, pendiente", "Solo si el resultado trae un operador y el concepto existe en Athena. Vacío cuando el número es exacto."],
        ["value_as_number", "Derivado", "Entero o decimal con punto, sin convertir comas ni cualitativos."],
        ["value_as_concept_id", "Vocabulario o vacío", "Solo con un concepto verificado para un resultado categórico. Si no hay mapeo, 0 o vacío según la revisión posterior."],
        ["unit_concept_id", "Vocabulario", "UCUM estándar cuando la coincidencia es exacta. 0 si hay unidad y no hay mapa aprobado. Vacío si no hay unidad."],
        ["range_low", "Derivado", "Solo el límite inferior de un rangoMuestra con la forma [ número - número ]."],
        ["range_high", "Derivado", "Solo el límite superior de esa misma forma."],
        ["provider_id", "Ausente", "No hay proveedor en los archivos."],
        ["visit_occurrence_id", "Directo", "Episodio, que ya es visit_occurrence_id."],
        ["visit_detail_id", "Ausente", "No hay visit detail."],
        ["measurement_source_value", "Directo", "Código original, con los ceros a la izquierda."],
        ["measurement_source_concept_id", "Vocabulario", "Concepto fuente LOINC cuando el código existe. 0 para un código local ausente del vocabulario."],
        ["unit_source_value", "Directo", "Texto original de la unidad."],
        ["unit_source_concept_id", "Vocabulario", "Concepto UCUM de la unidad cuando la coincidencia es exacta. Si no, 0 o vacío."],
        ["value_source_value", "Directo", "Resultado original, sin normalizar."],
        ["measurement_event_id", "Ausente", "No hay otro evento que enlazar."],
        ["meas_event_field_concept_id", "Ausente", "No hay evento enlazado."],
    ]
    lines.extend(_table(["Campo OMOP", "Tipo", "Propuesta"], proposal))
    lines.extend(
        [
            "",
            "Quedan fuera de esta propuesta DRUG_EXPOSURE y cualquier cambio de PERSON, DEATH, VISIT_OCCURRENCE o CONDITION_OCCURRENCE.",
            "",
        ]
    )
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _shared_descriptions(inventory: list[dict]) -> dict[str, set]:
    shared = defaultdict(set)
    for item in inventory:
        for description in item["descriptions"].split(" | "):
            if description:
                shared[normalize(description)].add(item["local_code"])
    return shared


def main() -> int:
    _self_check_result_classes()
    rows = read_lab_rows()
    births = _load_person_dates()
    deaths = _load_deaths()
    visits = _load_visits()
    structure = structural_report(rows, births, deaths, visits)
    result_counts, result_examples = result_inventory(rows)
    shapes, flags, range_summary = range_and_flags(rows)
    duplicates = exact_duplicates(rows)
    store = open_lab_index(rows)
    loinc = loinc_review(rows, store)
    local_codes = local_code_inventory(rows, store)
    units = unit_inventory(rows, store)
    diagnosis_targets = diagnosis_measurement_targets(store)
    shared = shared_evidence(rows)
    shared_codes = shared_code_comparison(rows)
    _write_csv("measurement_result_formats.csv", result_counts)
    _write_csv("measurement_result_examples.csv", result_examples)
    _write_csv("measurement_reference_shapes.csv", shapes)
    _write_csv("measurement_flag_values.csv", flags)
    _write_csv("measurement_h2_exact_duplicates.csv", duplicates)
    _write_csv("measurement_loinc_review.csv", loinc)
    _write_csv("measurement_local_codes.csv", local_codes)
    _write_csv("measurement_units.csv", units)
    _write_csv("measurement_diagnosis_targets.csv", diagnosis_targets)
    _write_csv("measurement_shared_local_codes.csv", shared_codes)
    write_report(
        {
            "rows": rows,
            "structure": structure,
            "result_counts": result_counts,
            "result_examples": result_examples,
            "shapes": shapes,
            "flags": flags,
            "range_summary": range_summary,
            "duplicates": duplicates,
            "loinc": loinc,
            "local_codes": local_codes,
            "units": units,
            "diagnosis_targets": diagnosis_targets,
            "shared": shared,
            "shared_codes": shared_codes,
        }
    )
    print(f"Rows: {len(rows)}")
    print(f"LOINC codes: {len(loinc)}")
    print(f"Local codes: {len(local_codes)}")
    print(f"H2 exact duplicate groups: {len(duplicates)}")
    print(f"Diagnosis Measurement target groups: {len(diagnosis_targets)}")
    print(f"Report: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
