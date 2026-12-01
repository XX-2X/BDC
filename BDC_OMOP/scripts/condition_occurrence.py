"""Build OMOP CDM v5.4 CONDITION_OCCURRENCE and the diagnosis lineage.

The official table has the 16 CDM fields only. Traceability stays in the lineage file.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

from assess_semantics import (
    DIAGNOSIS_FILES,
    TERMINOLOGY_TO_VOCABULARY,
    analyze_code,
    assignment_plan,
    classify_description,
    normalize,
    open_vocabulary_index,
    text_or_blank,
)
from person import SOURCE_DIR, is_missing, parse_person_id, read_source_csv
from visit_occurrence import _parse_event_date
from vocabulary import AS_OF_DATE, find_vocabulary_zip

CONDITION_COLUMNS = [
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_start_date",
    "condition_start_datetime",
    "condition_end_date",
    "condition_end_datetime",
    "condition_type_concept_id",
    "condition_status_concept_id",
    "stop_reason",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "condition_source_value",
    "condition_source_concept_id",
    "condition_status_source_value",
]

LINEAGE_COLUMNS = [
    "hospital",
    "source_file",
    "source_row",
    "person_id",
    "episode_id",
    "diagnosis_id",
    "terminology",
    "diagnosis_code",
    "description",
    "diagnosis_date",
    "diagnosis_time",
    "num_diag",
    "tipo_diagnostico",
    "source_concept_id",
    "source_concept_ids",
    "target_concept_id",
    "target_domain",
    "mapping_relationship",
    "mapping_disposition",
    "condition_occurrence_id",
    "exclusion_or_review_reason",
    "description_comparison_status",
]

CONDITION_REQUIRED = [
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_start_date",
    "condition_type_concept_id",
    "visit_occurrence_id",
    "condition_source_value",
    "condition_source_concept_id",
]

# Regression counts for this dataset. They do not create or remove rows.
EXPECTED_SOURCE_ROWS = 13415
EXPECTED_CONDITION_ROWS = 10580
EXPECTED_SOURCE_ROWS_REPRESENTED = 10287
EXPECTED_CONCEPT_ZERO_ROWS = 93
EXPECTED_MAPPED_ROWS = 10487
EXPECTED_SOURCE_ROWS_OUTSIDE = 3128
EXPECTED_CODE_NOT_FOUND_ROWS = 2
EXPECTED_DUPLICATE_GROUPS = 35

HOSPITAL_ORDER = {"Hospital 1": 1, "Hospital 2": 2, "Hospital 3": 3}

DIAGNOSIS_LAYOUT = [
    {
        **DIAGNOSIS_FILES[0],
        "date_field": "FechaDiag",
        "time_field": "HoraDiag",
        "datetime_field": None,
        "status_field": "Tipo_diagnostico",
        "num_diag_field": "NumDiag",
        "diagnosis_id_field": None,
    },
    {
        **DIAGNOSIS_FILES[1],
        "date_field": None,
        "time_field": None,
        "datetime_field": "fecha_hora_diagnostico",
        "status_field": None,
        "num_diag_field": None,
        "diagnosis_id_field": None,
    },
    {
        **DIAGNOSIS_FILES[2],
        "date_field": "fecha_dx",
        "time_field": None,
        "datetime_field": None,
        "status_field": None,
        "num_diag_field": None,
        "diagnosis_id_field": "id_dx",
    },
]


def read_diagnosis_rows(source_dir: Path | None = None) -> list[dict]:
    """Read every diagnosis row. source_row is the 1-based CSV line number."""
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    rows = []
    for spec in DIAGNOSIS_LAYOUT:
        frame = read_source_csv(source_dir / spec["file_name"])
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({spec['file_name']}, row {row_number})"
            event_date, date_text, clock = _parse_event_date(record, spec, context)
            if event_date is None:
                raise ValueError(f"{context}: diagnosis date is missing. No date was invented.")
            terminology = text_or_blank(record[spec["terminology_field"]])
            code = text_or_blank(record[spec["code_field"]])
            description = text_or_blank(record[spec["description_field"]]) if spec["description_field"] else ""
            rows.append(
                {
                    "hospital": spec["hospital"],
                    "source_file": spec["file_name"],
                    "source_row": row_number,
                    "person_id": parse_person_id(record[spec["person_field"]], context),
                    "episode_id": parse_person_id(record[spec["episode_field"]], f"{context}, {spec['episode_field']}"),
                    "diagnosis_id": _optional_text(record, spec["diagnosis_id_field"]),
                    "terminology": terminology,
                    "vocabulary_id": TERMINOLOGY_TO_VOCABULARY.get(terminology, ""),
                    "diagnosis_code": code,
                    "description": description,
                    "diagnosis_date": date_text,
                    "diagnosis_time": clock or "",
                    "num_diag": _optional_text(record, spec["num_diag_field"]),
                    "tipo_diagnostico": _optional_text(record, spec["status_field"]),
                }
            )
    return rows


def _optional_text(record: dict, field: str | None) -> str:
    if not field or is_missing(record.get(field)):
        return ""
    return str(record[field]).strip()


def _load_store(rows: list[dict]):
    keys = {
        (row["vocabulary_id"], row["diagnosis_code"])
        for row in rows
        if row["vocabulary_id"] and row["diagnosis_code"]
    }
    print(f"Diagnosis vocabulary keys: {len(keys)}", flush=True)
    return open_vocabulary_index(
        keys=keys,
        any_codes=set(),
        exact_names=set(),
        keep_vocabularies=set(),
        name_vocabularies=set(),
    )


def _description_index(store, analyses: dict) -> dict:
    other_names = defaultdict(set)
    for key, analysis in analyses.items():
        for concept in analysis["concepts"]:
            other_names[normalize(concept.concept_name)].add(key)
            for synonym, _language in store.synonyms(concept.concept_id):
                other_names[normalize(synonym)].add(key)
    return other_names


def _duplicate_rows(rows: list[dict]) -> set[tuple]:
    grouped = defaultdict(list)
    for row in rows:
        if row["hospital"] != "Hospital 2":
            continue
        key = (row["person_id"], row["episode_id"], row["terminology"], row["diagnosis_code"], row["diagnosis_date"], row["diagnosis_time"])
        grouped[key].append(row)
    marked = set()
    groups = 0
    for group in grouped.values():
        descriptions = {item["description"] for item in group}
        if len(group) < 2 or len(descriptions) < 2:
            continue
        groups += 1
        for item in group:
            marked.add((item["hospital"], item["source_row"]))
    return marked, groups


def _lineage_row(row: dict, **values) -> dict:
    base = {
        "hospital": row["hospital"],
        "source_file": row["source_file"],
        "source_row": row["source_row"],
        "person_id": row["person_id"],
        "episode_id": row["episode_id"],
        "diagnosis_id": row["diagnosis_id"],
        "terminology": row["terminology"],
        "diagnosis_code": row["diagnosis_code"],
        "description": row["description"],
        "diagnosis_date": row["diagnosis_date"],
        "diagnosis_time": row["diagnosis_time"],
        "num_diag": row["num_diag"],
        "tipo_diagnostico": row["tipo_diagnostico"],
        "source_concept_id": None,
        "source_concept_ids": "",
        "target_concept_id": None,
        "target_domain": "",
        "mapping_relationship": "",
        "mapping_disposition": "",
        "condition_occurrence_id": None,
        "exclusion_or_review_reason": "",
        "description_comparison_status": "not compared",
    }
    base.update(values)
    return base


def _issue(issue_type: str, issue_category: str, row: dict, description: str) -> dict:
    event = row["diagnosis_date"]
    if row["diagnosis_time"]:
        event = f"{event} {row['diagnosis_time']}"
    return {
        "severity": "WARNING",
        "issue_category": issue_category,
        "issue_type": issue_type,
        "hospital": row["hospital"],
        "person_id": row["person_id"],
        "visit_occurrence_id": row["episode_id"],
        "source_table": row["source_file"],
        "source_row": row["source_row"],
        "event_datetime": event,
        "description": description,
    }


def _condition_stub(row: dict, concept_id: int, source_concept_id: int) -> dict:
    status = row["tipo_diagnostico"] or None
    clock = row["diagnosis_time"]
    return {
        "hospital": row["hospital"],
        "source_row": row["source_row"],
        "person_id": row["person_id"],
        "condition_concept_id": concept_id,
        "condition_start_date": row["diagnosis_date"],
        "condition_start_datetime": f"{row['diagnosis_date']} {clock}" if clock else None,
        "condition_end_date": None,
        "condition_end_datetime": None,
        "condition_type_concept_id": 0,
        "condition_status_concept_id": None,
        "stop_reason": None,
        "provider_id": None,
        "visit_occurrence_id": row["episode_id"],
        "visit_detail_id": None,
        "condition_source_value": row["diagnosis_code"],
        "condition_source_concept_id": source_concept_id,
        "condition_status_source_value": status,
    }


def build_condition_occurrence(store=None, source_dir: Path | None = None):
    """Return the official table, the lineage table, quality issues, and counts."""
    # Read source data
    rows = read_diagnosis_rows(source_dir)
    if store is None:
        store = _load_store(rows)
    if store.as_of != AS_OF_DATE:
        raise ValueError(f"Vocabulary evaluation date is {store.as_of}, expected {AS_OF_DATE}.")
    if Path(store.zip_path).resolve() != find_vocabulary_zip().resolve():
        raise ValueError("Vocabulary index was built from a different package than data/vocabulary.")

    # Map source codes to standard concepts
    keys = sorted({(row["vocabulary_id"], row["diagnosis_code"]) for row in rows if row["vocabulary_id"] and row["diagnosis_code"]})
    analyses = {key: analyze_code(store, key[0], key[1], "Condition") for key in keys}
    other_names = _description_index(store, analyses)
    duplicate_rows, duplicate_groups = _duplicate_rows(rows)

    # Build OMOP records and record data quality issues
    outputs = []
    lineage = []
    issues = []
    partial_codes = []
    for row in rows:
        _convert_row(row, analyses, other_names, store, duplicate_rows, outputs, lineage, issues, partial_codes)

    outputs.sort(key=lambda item: (HOSPITAL_ORDER[item["hospital"]], item["source_row"], item["condition_concept_id"]))
    id_by_target = {}
    for number, item in enumerate(outputs, start=1):
        item["condition_occurrence_id"] = number
        id_by_target[(item["hospital"], item["source_row"], item["condition_concept_id"])] = number
    for item in lineage:
        target_id = item["target_concept_id"]
        if target_id is None:
            continue
        if item["mapping_relationship"] == "Maps to value":
            continue
        if item["target_domain"] not in ("", "Condition") and int(target_id) != 0:
            continue
        if item["exclusion_or_review_reason"] in ("domain is not Condition", "mapping target absent from CONCEPT.csv"):
            continue
        assigned = id_by_target.get((item["hospital"], item["source_row"], int(target_id)))
        if assigned is not None:
            item["condition_occurrence_id"] = assigned

    condition_df = _condition_frame(outputs)
    lineage_df = _lineage_frame(lineage)
    represented = {
        (item["hospital"], item["source_row"])
        for item in lineage
        if item["condition_occurrence_id"] is not None
    }
    stats = {
        "source_rows": len(rows),
        "condition_rows": len(condition_df),
        "by_hospital": dict(Counter(item["hospital"] for item in outputs)),
        "mapped_rows": int((condition_df["condition_concept_id"] != 0).sum()) if len(condition_df) else 0,
        "concept_zero_rows": int((condition_df["condition_concept_id"] == 0).sum()) if len(condition_df) else 0,
        "source_rows_represented": len(represented),
        "source_rows_outside": len(rows) - len(represented),
        "code_not_found_rows": sum(1 for row in rows if _is_not_found(row, analyses)),
        "duplicate_groups": duplicate_groups,
        "partial_codes": sorted(set(partial_codes)),
        "issues": len(issues),
        "lineage_rows": len(lineage),
        "lineage_source_records": len({(item["hospital"], item["source_file"], item["source_row"]) for item in lineage}),
    }
    return condition_df, lineage_df, issues, stats, store


def _is_not_found(row: dict, analyses: dict) -> bool:
    if not row["diagnosis_code"] or not row["vocabulary_id"]:
        return False
    analysis = analyses[(row["vocabulary_id"], row["diagnosis_code"])]
    return analysis["disposition"] == "NOT_FOUND"


def _convert_row(row, analyses, other_names, store, duplicate_rows, outputs, lineage, issues, partial_codes) -> None:
    description_status = "not compared"
    analysis = None
    disposition = ""
    if not row["diagnosis_code"]:
        disposition = "MISSING_CODE"
        reason = "code missing"
    elif not row["vocabulary_id"]:
        disposition = "UNKNOWN_TERMINOLOGY"
        reason = "terminology is not ICD-9-CM, ICD-10-CM, or SNOMED CT"
    else:
        analysis = analyses[(row["vocabulary_id"], row["diagnosis_code"])]
        disposition = analysis["disposition"]
        reason = ""
        if row["hospital"] == "Hospital 2":
            texts = []
            for concept in analysis["concepts"]:
                texts.append(concept.concept_name)
                texts.extend(synonym for synonym, _language in store.synonyms(concept.concept_id))
            description_status, _detail = classify_description(
                row["description"],
                texts,
                other_names,
                (row["vocabulary_id"], row["diagnosis_code"]),
            )
    plan = assignment_plan(analysis, disposition or "MISSING_CODE")
    selection = analysis["source_selection"] if analysis else {"status": "none", "concept_ids": [], "selected_id": None}
    selected_id = selection["selected_id"]
    source_ids = "; ".join(str(concept_id) for concept_id in selection["concept_ids"])
    review_bits = []
    if (row["hospital"], row["source_row"]) in duplicate_rows:
        review_bits.append("possible duplicate")
        issues.append(_issue(
            "DIAGNOSIS_POSSIBLE_DUPLICATE",
            "SOURCE",
            row,
            "Same patient, episode, terminology, code, and time with different descriptions. The rows are kept.",
        ))
    if description_status == "possible_semantic_mismatch":
        review_bits.append("possible description mismatch")
        issues.append(_issue(
            "DIAGNOSIS_DESCRIPTION_MISMATCH",
            "SOURCE",
            row,
            "The description matches another concept name and is not close to this code. The official code mapping is kept.",
        ))
    if analysis and ("historical_map_used" in analysis["flags"] or "historical_only" in analysis["flags"]):
        review_bits.append("historical mapping used")
        historical_detail = (
            "The current concept has no Maps to. A historical concept of the same code supplied the standard target."
            if "historical_map_used" in analysis["flags"]
            else "No current source concept exists. The mapping uses a historical concept of the same code."
        )
        issues.append(_issue("HISTORICAL_MAPPING_USED", "MAPPING", row, historical_detail))
    if analysis and analysis["unresolved"]:
        partial_codes.append(f"{row['vocabulary_id']} {row['diagnosis_code']}")
        issues.append(_issue(
            "MAPPING_TARGET_UNRESOLVED",
            "MAPPING",
            row,
            "A current Maps to target is absent from CONCEPT.csv. Valid targets are kept when they exist.",
        ))

    common = {
        "source_concept_ids": source_ids,
        "mapping_disposition": disposition,
        "description_comparison_status": description_status,
    }
    if selection["status"] == "ambiguous":
        lineage.append(_lineage_row(
            row,
            source_concept_ids=source_ids,
            mapping_disposition=disposition,
            description_comparison_status=description_status,
            exclusion_or_review_reason="source concepts disagree",
        ))
        return
    if analysis is None or disposition == "NOT_FOUND":
        if disposition == "NOT_FOUND":
            issues.append(_issue(
                "DIAGNOSIS_CODE_NOT_FOUND",
                "MAPPING",
                row,
                "The diagnosis code is not in the Athena package. No CONDITION_OCCURRENCE row was created.",
            ))
            reason = "code not found"
        lineage.append(_lineage_row(
            row,
            mapping_disposition=disposition,
            description_comparison_status=description_status,
            exclusion_or_review_reason=reason,
        ))
        return

    if selected_id is None:
        raise ValueError(
            f"{row['hospital']} row {row['source_row']}: source concept was not selected. No identifier was invented."
        )

    seen = set()
    wrote_condition_target = False
    for target in analysis["target_rows"]:
        if target["source_concept_id"] not in analysis["basis_ids"]:
            continue
        identity = (target["relationship_id"], target["target_concept_id"])
        if identity in seen:
            continue
        seen.add(identity)
        target_reason = ""
        domain = target["target_domain_id"]
        if target["relationship_id"] == "Maps to value":
            target_reason = "Maps to value is not used as condition_concept_id"
        elif target["target_found"] == "no":
            target_reason = "mapping target absent from CONCEPT.csv"
        elif target["counts_as_valid_standard"] == "yes" and domain != "Condition":
            target_reason = "domain is not Condition"
        elif target["counts_as_valid_standard"] != "yes":
            target_reason = "target is not a current standard concept"
        else:
            wrote_condition_target = True
        if review_bits and not target_reason:
            target_reason = "; ".join(review_bits)
        lineage.append(_lineage_row(
            row,
            source_concept_id=selected_id,
            source_concept_ids=source_ids,
            target_concept_id=target["target_concept_id"],
            target_domain=domain,
            mapping_relationship=target["relationship_id"],
            mapping_disposition=disposition,
            description_comparison_status=description_status,
            exclusion_or_review_reason=target_reason,
        ))

    if plan["route"] == "unmapped_condition_concept_0":
        issues.append(_issue(
            "CONDITION_UNMAPPED",
            "MAPPING",
            row,
            "Condition-domain code has no current standard target. condition_concept_id 0 is stored.",
        ))
        if not wrote_condition_target:
            lineage.append(_lineage_row(
                row,
                source_concept_id=selected_id,
                source_concept_ids=source_ids,
                target_concept_id=0,
                target_domain="Condition",
                mapping_disposition=disposition,
                description_comparison_status=description_status,
                exclusion_or_review_reason="; ".join(review_bits + ["unmapped Condition concept"]),
            ))
        outputs.append(_condition_stub(row, 0, selected_id))
        return

    if plan["output_rows"] <= 0:
        if not seen:
            outside = "domain is not Condition" if disposition == "NON_FOCUS_ONLY" else (reason or "not loaded into CONDITION_OCCURRENCE")
            lineage.append(_lineage_row(
                row,
                source_concept_id=selected_id,
                source_concept_ids=source_ids,
                mapping_disposition=disposition,
                description_comparison_status=description_status,
                exclusion_or_review_reason=outside,
            ))
        return

    emitted = []
    for concept in analysis["verified"]:
        if concept.domain_id != "Condition":
            continue
        emitted.append(concept.concept_id)
        outputs.append(_condition_stub(row, concept.concept_id, selected_id))
    planned = [concept.concept_id for concept in analysis["verified"] if concept.domain_id == "Condition"]
    if emitted != planned or len(emitted) != plan["output_rows"]:
        raise ValueError(
            f"{row['hospital']} row {row['source_row']}: official Condition targets were not all written."
        )
    if not wrote_condition_target:
        raise ValueError(
            f"{row['hospital']} row {row['source_row']}: a Condition target was counted but not written to the lineage."
        )


def _condition_frame(outputs: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(outputs)
    if frame.empty:
        frame = pd.DataFrame(columns=CONDITION_COLUMNS + ["hospital", "source_row"])
    frame = frame[CONDITION_COLUMNS]
    integer_columns = [
        "condition_occurrence_id",
        "person_id",
        "condition_concept_id",
        "condition_type_concept_id",
        "condition_status_concept_id",
        "provider_id",
        "visit_occurrence_id",
        "visit_detail_id",
        "condition_source_concept_id",
    ]
    for column in integer_columns:
        frame[column] = frame[column].astype("Int64")
    for column in [
        "condition_start_date",
        "condition_start_datetime",
        "condition_end_date",
        "condition_end_datetime",
        "stop_reason",
        "condition_source_value",
        "condition_status_source_value",
    ]:
        frame[column] = frame[column].astype("string")
    return frame


def _lineage_frame(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=LINEAGE_COLUMNS)
    for column in ["person_id", "episode_id", "source_row", "source_concept_id", "target_concept_id", "condition_occurrence_id"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Int64")
    for column in LINEAGE_COLUMNS:
        if column not in ("person_id", "episode_id", "source_row", "source_concept_id", "target_concept_id", "condition_occurrence_id"):
            frame[column] = frame[column].astype("string")
    return frame


def validate_condition_occurrence(
    condition_df: pd.DataFrame,
    lineage_df: pd.DataFrame,
    person_df: pd.DataFrame,
    visit_df: pd.DataFrame,
    store,
    stats: dict,
    check,
) -> None:
    """Blocking checks for the official table. Expected counts are regression checks."""
    check(
        "CONDITION_OCCURRENCE has the 16 official columns",
        list(condition_df.columns) == CONDITION_COLUMNS,
        ", ".join(condition_df.columns),
    )
    check(
        "CONDITION_OCCURRENCE primary keys are unique",
        condition_df["condition_occurrence_id"].is_unique and condition_df["condition_occurrence_id"].notna().all(),
        f"rows {len(condition_df)}",
    )
    missing_required = [
        column
        for column in CONDITION_REQUIRED
        if condition_df[column].isna().any() or (condition_df[column].astype("string").str.strip() == "").any()
    ]
    check("CONDITION_OCCURRENCE required fields are present", not missing_required, ", ".join(missing_required) or "ok")
    person_ids = set(person_df["person_id"].astype(int))
    visit_person = {}
    visit_dates = {}
    for row in visit_df.itertuples(index=False):
        visit_id = int(row.visit_occurrence_id)
        visit_person[visit_id] = int(row.person_id)
        visit_dates[visit_id] = (str(row.visit_start_date)[:10], str(row.visit_end_date)[:10])
    unknown_person = sorted({int(value) for value in condition_df["person_id"] if int(value) not in person_ids})
    check("CONDITION_OCCURRENCE person_id exists in PERSON", not unknown_person, str(unknown_person[:5]) or "ok")
    unknown_visit = sorted({int(value) for value in condition_df["visit_occurrence_id"] if int(value) not in visit_person})
    check("CONDITION_OCCURRENCE visit_occurrence_id exists in VISIT_OCCURRENCE", not unknown_visit, str(unknown_visit[:5]) or "ok")
    disagreed = []
    outside_visit = []
    output_keys = []
    for row in condition_df.itertuples(index=False):
        visit_id = int(row.visit_occurrence_id)
        owner = visit_person.get(visit_id)
        if owner is not None and owner != int(row.person_id):
            disagreed.append(visit_id)
        dates = visit_dates.get(visit_id)
        if dates is not None:
            recorded = str(row.condition_start_date)
            if recorded < dates[0] or recorded > dates[1]:
                outside_visit.append(int(row.condition_occurrence_id))
        output_keys.append((int(row.person_id), visit_id, str(row.condition_source_value), str(row.condition_start_date), int(row.condition_concept_id), int(row.condition_occurrence_id)))
    check("Diagnosis person matches the visit person", not disagreed, str(disagreed[:5]) or "ok")
    check("Diagnosis date is inside the derived visit dates", not outside_visit, str(outside_visit[:5]) or "ok")

    loaded = lineage_df.loc[lineage_df["condition_occurrence_id"].notna()].copy()
    code_mismatch = []
    date_mismatch = []
    datetime_mismatch = []
    for row in loaded.itertuples(index=False):
        official = condition_df.loc[condition_df["condition_occurrence_id"] == row.condition_occurrence_id]
        if len(official) != 1:
            code_mismatch.append(int(row.condition_occurrence_id))
            continue
        official_row = official.iloc[0]
        if str(official_row["condition_source_value"]) != str(row.diagnosis_code):
            code_mismatch.append(int(row.condition_occurrence_id))
        if str(official_row["condition_start_date"]) != str(row.diagnosis_date):
            date_mismatch.append(int(row.condition_occurrence_id))
        expected_datetime = f"{row.diagnosis_date} {row.diagnosis_time}" if str(row.diagnosis_time) else ""
        actual_datetime = "" if pd.isna(official_row["condition_start_datetime"]) else str(official_row["condition_start_datetime"])
        if actual_datetime != expected_datetime:
            datetime_mismatch.append(int(row.condition_occurrence_id))
    check("Source diagnosis codes are preserved", not code_mismatch, str(code_mismatch[:5]) or "ok")
    check("Source diagnosis dates are preserved", not date_mismatch, str(date_mismatch[:5]) or "ok")
    check("Source diagnosis datetimes are preserved", not datetime_mismatch, str(datetime_mismatch[:5]) or "ok")

    bad_concepts = []
    bad_maps = []
    bad_sources = []
    for row in condition_df.itertuples(index=False):
        concept_id = int(row.condition_concept_id)
        source_id = int(row.condition_source_concept_id)
        if concept_id == 0:
            source = store.concept(source_id)
            if source is None or source.domain_id != "Condition" or source.concept_code != str(row.condition_source_value):
                bad_sources.append(int(row.condition_occurrence_id))
            continue
        target = store.concept(concept_id)
        if target is None or not target.is_standard() or target.domain_id != "Condition":
            bad_concepts.append(concept_id)
            continue
        source = store.concept(source_id)
        if source is None or source.concept_code != str(row.condition_source_value):
            bad_sources.append(int(row.condition_occurrence_id))
            continue
        maps = store.valid_relationships(source_id, "Maps to")
        mapped = any(item.concept_id_2 == concept_id for item in maps)
        identity = source_id == concept_id and source.is_standard()
        if not mapped and not identity:
            bad_maps.append(int(row.condition_occurrence_id))
    check("Non-zero condition concepts are current standard Condition concepts", not bad_concepts, str(bad_concepts[:5]) or "ok")
    check("Each mapped row has a current Maps to or is itself the standard concept", not bad_maps, str(bad_maps[:5]) or "ok")
    check("condition_source_concept_id matches the source code", not bad_sources, str(bad_sources[:5]) or "ok")

    source_target_pairs = loaded.groupby(["hospital", "source_row", "target_concept_id"]).size()
    repeated_targets = int((source_target_pairs > 1).sum()) if len(loaded) else 0
    check(
        "The ETL does not repeat a source row and target",
        repeated_targets == 0 and len(output_keys) == len(set(output_keys)),
        f"repeated lineage targets {repeated_targets}",
    )
    loaded_targets = defaultdict(set)
    for row in loaded.itertuples(index=False):
        loaded_targets[(row.hospital, int(row.source_row))].add(int(row.target_concept_id))
    official_targets = defaultdict(set)
    for row in lineage_df.itertuples(index=False):
        if str(row.mapping_relationship) == "Maps to value":
            continue
        if str(row.target_domain) != "Condition":
            continue
        if "absent" in str(row.exclusion_or_review_reason) or "not a current standard" in str(row.exclusion_or_review_reason):
            continue
        if pd.isna(row.target_concept_id):
            continue
        official_targets[(row.hospital, int(row.source_row))].add(int(row.target_concept_id))
    incomplete = [key for key, targets in official_targets.items() if targets != loaded_targets.get(key, set())]
    check("Official Condition targets are all present in CONDITION_OCCURRENCE", not incomplete, str(incomplete[:5]) or "ok")

    source_keys = set(zip(lineage_df["hospital"].astype(str), lineage_df["source_row"].astype(int)))
    check(
        "Every original diagnosis row is in the lineage",
        len(source_keys) == stats["source_rows"],
        f"lineage sources {len(source_keys)}; read {stats['source_rows']}",
    )
    type_values = set(condition_df["condition_type_concept_id"].dropna().astype(int))
    check("condition_type_concept_id is 0", type_values == {0}, str(sorted(type_values)))
    status_null = condition_df["condition_status_concept_id"].isna().all()
    end_null = condition_df["condition_end_date"].isna().all() and condition_df["condition_end_datetime"].isna().all()
    check("condition_status_concept_id, end date, and end datetime are null", bool(status_null and end_null), "ok" if status_null and end_null else "a required null field was filled")
    _validate_lineage_agreement(condition_df, lineage_df, store, check)

    _regression(check, "Original diagnosis records", stats["source_rows"], EXPECTED_SOURCE_ROWS)
    _regression(check, "CONDITION_OCCURRENCE records", stats["condition_rows"], EXPECTED_CONDITION_ROWS)
    _regression(check, "Original rows represented", stats["source_rows_represented"], EXPECTED_SOURCE_ROWS_REPRESENTED)
    _regression(check, "Output rows with condition_concept_id 0", stats["concept_zero_rows"], EXPECTED_CONCEPT_ZERO_ROWS)
    _regression(check, "Mapped Condition rows", stats["mapped_rows"], EXPECTED_MAPPED_ROWS)
    _regression(check, "Original rows outside CONDITION_OCCURRENCE", stats["source_rows_outside"], EXPECTED_SOURCE_ROWS_OUTSIDE)
    _regression(check, "Original rows with code not found", stats["code_not_found_rows"], EXPECTED_CODE_NOT_FOUND_ROWS)
    _regression(check, "Hospital 2 possible duplicate groups", stats["duplicate_groups"], EXPECTED_DUPLICATE_GROUPS)


def _text(value) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _expected_loaded_concept_ids(analysis) -> set[int]:
    """Official Condition targets for one code, recomputed from the Athena analysis."""
    if analysis is None:
        return set()
    plan = assignment_plan(analysis, analysis["disposition"])
    if plan["output_rows"] <= 0:
        return set()
    if plan["route"] == "unmapped_condition_concept_0":
        return {0}
    return {int(concept.concept_id) for concept in analysis["verified"] if concept.domain_id == "Condition"}


def _validate_lineage_agreement(condition_df, lineage_df, store, check) -> None:
    """Compare source files, lineage, and OMOP rows. Counts alone are not the check."""
    source_rows = read_diagnosis_rows()
    source_by_key = {(row["hospital"], row["source_file"], row["source_row"]): row for row in source_rows}
    lineage_keys = {
        (str(row.hospital), str(row.source_file), int(row.source_row))
        for row in lineage_df.itertuples(index=False)
    }
    missing_keys = sorted(set(source_by_key) - lineage_keys)
    extra_keys = sorted(lineage_keys - set(source_by_key))
    check(
        "Lineage source keys match the diagnosis files",
        not missing_keys and not extra_keys,
        f"missing {missing_keys[:3]}; extra {extra_keys[:3]}" if missing_keys or extra_keys else "ok",
    )
    check(
        "Lineage physical rows and distinct source records",
        len(lineage_keys) == len(source_rows),
        f"physical lineage rows {len(lineage_df)}; distinct source records {len(lineage_keys)}; source file rows {len(source_rows)}",
    )

    official_ids = {int(value) for value in condition_df["condition_occurrence_id"]}
    linked_ids = set()
    dangling = []
    for row in lineage_df.itertuples(index=False):
        if pd.isna(row.condition_occurrence_id):
            continue
        occurrence_id = int(row.condition_occurrence_id)
        linked_ids.add(occurrence_id)
        if occurrence_id not in official_ids:
            dangling.append(occurrence_id)
    unlinked = sorted(official_ids - linked_ids)
    check(
        "Every CONDITION_OCCURRENCE row is referenced by the lineage",
        not unlinked,
        str(unlinked[:5]) or "ok",
    )
    check(
        "Every lineage condition_occurrence_id exists in CONDITION_OCCURRENCE",
        not dangling,
        str(dangling[:5]) or "ok",
    )

    analyses = {}
    for row in source_rows:
        key = (row["vocabulary_id"], row["diagnosis_code"])
        if not key[0] or not key[1] or key in analyses:
            continue
        analyses[key] = analyze_code(store, key[0], key[1], "Condition")

    by_occurrence = {
        int(row.condition_occurrence_id): row
        for row in condition_df.itertuples(index=False)
    }
    loaded_concepts = defaultdict(set)
    field_mismatch = []
    vocabulary_mismatch = []
    target_mismatch = []
    for row in lineage_df.itertuples(index=False):
        key = (str(row.hospital), str(row.source_file), int(row.source_row))
        source = source_by_key.get(key)
        if source is None:
            continue
        if (
            int(row.person_id) != source["person_id"]
            or int(row.episode_id) != source["episode_id"]
            or _text(row.terminology) != source["terminology"]
            or _text(row.diagnosis_code) != source["diagnosis_code"]
            or _text(row.diagnosis_date) != source["diagnosis_date"]
            or _text(row.diagnosis_time) != source["diagnosis_time"]
            or _text(row.tipo_diagnostico) != source["tipo_diagnostico"]
        ):
            field_mismatch.append(key)
        if pd.isna(row.condition_occurrence_id):
            continue
        official = by_occurrence.get(int(row.condition_occurrence_id))
        if official is None:
            continue
        loaded_concepts[key].add(int(official.condition_concept_id))
        status = "" if pd.isna(official.condition_status_source_value) else _text(official.condition_status_source_value)
        if (
            int(official.person_id) != source["person_id"]
            or int(official.visit_occurrence_id) != source["episode_id"]
            or _text(official.condition_source_value) != source["diagnosis_code"]
            or _text(official.condition_start_date) != source["diagnosis_date"]
            or status != source["tipo_diagnostico"]
        ):
            field_mismatch.append(key)
        expected_datetime = f"{source['diagnosis_date']} {source['diagnosis_time']}" if source["diagnosis_time"] else ""
        actual_datetime = "" if pd.isna(official.condition_start_datetime) else _text(official.condition_start_datetime)
        if actual_datetime != expected_datetime:
            field_mismatch.append(key)
        source_concept = store.concept(int(official.condition_source_concept_id))
        expected_vocabulary = source["vocabulary_id"]
        if source_concept is None or source_concept.vocabulary_id != expected_vocabulary or source_concept.concept_code != source["diagnosis_code"]:
            vocabulary_mismatch.append(key)
        lineage_target = 0 if pd.isna(row.target_concept_id) else int(row.target_concept_id)
        if lineage_target != int(official.condition_concept_id):
            target_mismatch.append(int(row.condition_occurrence_id))

    expected_by_key = {}
    concept_mismatch = []
    for key, source in source_by_key.items():
        analysis = analyses.get((source["vocabulary_id"], source["diagnosis_code"]))
        expected = _expected_loaded_concept_ids(analysis)
        expected_by_key[key] = expected
        if loaded_concepts.get(key, set()) != expected:
            concept_mismatch.append(key)
    check(
        "Loaded rows preserve patient, episode, terminology, code, date, time, and P/S",
        not field_mismatch,
        str(field_mismatch[:3]) or "ok",
    )
    check(
        "Source concept vocabulary matches the original terminology",
        not vocabulary_mismatch,
        str(vocabulary_mismatch[:3]) or "ok",
    )
    check(
        "Lineage target concept matches the CONDITION_OCCURRENCE concept",
        not target_mismatch,
        str(target_mismatch[:5]) or "ok",
    )
    check(
        "Loaded concepts match the official Athena Condition targets",
        not concept_mismatch,
        str(concept_mismatch[:3]) or "ok",
    )


def _regression(check, name: str, found: int, expected: int) -> None:
    check(f"Current dataset has {expected} {name}", found == expected, f"found {found}", blocking=False)
