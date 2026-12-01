"""Explore the three medication files for a later DRUG_EXPOSURE transformation.

This script does not write DRUG_EXPOSURE.csv, does not edit the STTM, and does
not approve a drug mapping. A code with more than one standard Drug target is
left unresolved.
"""

from __future__ import annotations

import pickle
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from assess_semantics import CACHE_PATH, analyze_code, open_vocabulary_index
from data_quality import load_death_index
from person import SOURCE_DIR, is_missing, parse_person_id

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"
EXPLORATION_DIR = PROJECT_ROOT / "data" / "exploration"
REPORT_PATH = PROJECT_ROOT / "documentation" / "drug_source_assessment.md"

DRUG_CLASSES = {
    "Ingredient",
    "Clinical Drug",
    "Branded Drug",
    "Clinical Drug Comp",
    "Branded Drug Comp",
    "Clinical Drug Form",
    "Branded Drug Form",
    "Clinical Pack",
    "Branded Pack",
    "Marketed Product",
    "Quant Clinical Drug",
    "Quant Branded Drug",
}

FILES = [
    {
        "hospital": "Hospital 1",
        "file_name": "farmacos_hospital1.csv",
        "person": "NHC",
        "episode": "idEpisodi",
        "prescription": "idPrec",
        "code": "code_ATC",
        "vocabulary": "ATC",
        "description": "Descripcion_farmaco",
        "local_code": "Local_Drugname",
        "start_date": "IniDiaPres",
        "end_date": "FinDiaPres",
        "start_time": "IniHourPres",
        "end_time": "FinHourPres",
        "frequency": "FrecUso",
        "route": "idViaAdm",
        "duration": "dias_tratamiento",
        "sum_min": "DiaSumMin",
        "sum_max": "DiaSumMax",
    },
    {
        "hospital": "Hospital 2",
        "file_name": "farmacos_hospital2.csv",
        "person": "paciente_id",
        "episode": "episodio_id",
        "prescription": "prescripcion_id",
        "code": "codigo_atc",
        "vocabulary": "ATC",
        "description": "text_farmaco",
        "local_code": "",
        "start_date": "fecha_hora_inicio",
        "end_date": "fecha_hora_fin",
        "start_time": "",
        "end_time": "",
        "frequency": "frecuencia_farmaco",
        "route": "via_administracion",
        "duration": "",
        "sum_min": "",
        "sum_max": "",
    },
    {
        "hospital": "Hospital 3",
        "file_name": "farmacos_hospital3.csv",
        "person": "id_px",
        "episode": "id_epi",
        "prescription": "id_drugp",
        "code": "codi_snomed",
        "vocabulary": "SNOMED",
        "description": "nom_drug",
        "local_code": "",
        "start_date": "fecha_inicio",
        "end_date": "fecha_fin",
        "start_time": "",
        "end_time": "",
        "frequency": "frec_snomed",
        "route": "route_snomed",
        "duration": "",
        "sum_min": "",
        "sum_max": "",
    },
]


def _text(record: dict, field: str) -> str:
    if not field or is_missing(record.get(field)):
        return ""
    return str(record[field]).strip()


def _split_datetime(text: str) -> tuple[str, str, str]:
    """Return date, clock, and a status of empty, date, datetime, or invalid."""
    if text == "":
        return "", "", "empty"
    for pattern, kind in (("%Y-%m-%d %H:%M:%S", "datetime"), ("%Y-%m-%d", "date")):
        try:
            parsed = datetime.strptime(text, pattern)
        except ValueError:
            continue
        clock = parsed.strftime("%H:%M:%S") if kind == "datetime" else ""
        return parsed.strftime("%Y-%m-%d"), clock, kind
    return "", "", "invalid"


def read_drug_rows() -> list[dict]:
    rows = []
    for spec in FILES:
        frame = pd.read_csv(SOURCE_DIR / spec["file_name"], dtype=str, keep_default_na=False)
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({spec['file_name']}, row {row_number})"
            start_date, start_clock, start_status = _split_datetime(_text(record, spec["start_date"]))
            end_date, end_clock, end_status = _split_datetime(_text(record, spec["end_date"]))
            if spec["start_time"]:
                start_clock = _text(record, spec["start_time"])
            if spec["end_time"]:
                end_clock = _text(record, spec["end_time"])
            rows.append(
                {
                    "hospital": spec["hospital"],
                    "source_file": spec["file_name"],
                    "source_row": row_number,
                    "columns": list(frame.columns),
                    "person_id": parse_person_id(record[spec["person"]], context),
                    "episode_id": parse_person_id(record[spec["episode"]], f"{context}, episode"),
                    "prescription_id": _text(record, spec["prescription"]),
                    "code": _text(record, spec["code"]),
                    "vocabulary": spec["vocabulary"],
                    "description": _text(record, spec["description"]),
                    "local_code": _text(record, spec["local_code"]),
                    "start_date": start_date,
                    "start_clock": start_clock,
                    "start_status": start_status,
                    "end_date": end_date,
                    "end_clock": end_clock,
                    "end_status": end_status,
                    "frequency": _text(record, spec["frequency"]),
                    "route": _text(record, spec["route"]),
                    "duration": _text(record, spec["duration"]),
                    "sum_min": _text(record, spec["sum_min"]),
                    "sum_max": _text(record, spec["sum_max"]),
                    "record": record,
                }
            )
    return rows


def _load_reference() -> tuple[dict, dict, dict]:
    person = pd.read_csv(OUTPUT_DIR / "PERSON.csv", dtype=str, keep_default_na=False)
    births = {int(row.person_id): str(row.birth_datetime)[:10] for row in person.itertuples(index=False)}
    deaths = {
        person_id: item["death_date"].isoformat()
        for person_id, item in load_death_index().items()
    }
    visit = pd.read_csv(OUTPUT_DIR / "VISIT_OCCURRENCE.csv", dtype=str, keep_default_na=False)
    visits = {
        int(row.visit_occurrence_id): {
            "person_id": int(row.person_id),
            "start": str(row.visit_start_date),
            "end": str(row.visit_end_date),
        }
        for row in visit.itertuples(index=False)
    }
    return births, deaths, visits


def _date_flags(row: dict, births: dict, deaths: dict, visits: dict) -> dict:
    flags = Counter()
    if row["start_status"] == "invalid":
        flags["invalid_start"] += 1
    if row["end_status"] == "invalid":
        flags["invalid_end"] += 1
    if row["end_status"] == "empty":
        flags["missing_end"] += 1
    if row["start_date"] and row["end_date"] and row["end_date"] < row["start_date"]:
        flags["end_before_start"] += 1
    birth = births.get(row["person_id"])
    if birth and row["start_date"] and row["start_date"] < birth:
        flags["start_before_birth"] += 1
    death = deaths.get(row["person_id"])
    if death and row["start_date"] and row["start_date"] > death:
        flags["start_after_death"] += 1
    if death and row["end_date"] and row["end_date"] > death:
        flags["end_after_death"] += 1
    visit = visits.get(row["episode_id"])
    if visit is None:
        flags["episode_not_in_visit"] += 1
    else:
        if visit["person_id"] != row["person_id"]:
            flags["episode_person_mismatch"] += 1
        if row["end_date"] and row["end_date"] > visit["end"]:
            flags["end_after_derived_visit"] += 1
        if row["start_date"] and (row["start_date"] < visit["start"] or row["start_date"] > visit["end"]):
            flags["start_outside_derived_visit"] += 1
    if row["person_id"] not in births:
        flags["person_not_in_person"] += 1
    return flags


def _duration_agreement(rows: list[dict]) -> dict:
    compared = 0
    equal_inclusive = 0
    equal_exclusive = 0
    other = 0
    sum_min_is_start = 0
    sum_max_is_end = 0
    sum_rows = 0
    for row in rows:
        if row["hospital"] != "Hospital 1":
            continue
        if row["sum_min"] or row["sum_max"]:
            sum_rows += 1
            if row["sum_min"] == row["start_date"]:
                sum_min_is_start += 1
            if row["sum_max"] == row["end_date"]:
                sum_max_is_end += 1
        if not row["duration"] or not row["start_date"] or not row["end_date"]:
            continue
        compared += 1
        start = datetime.strptime(row["start_date"], "%Y-%m-%d").date()
        end = datetime.strptime(row["end_date"], "%Y-%m-%d").date()
        inclusive = (end - start).days + 1
        exclusive = (end - start).days
        try:
            recorded = int(row["duration"])
        except ValueError:
            other += 1
            continue
        if recorded == inclusive:
            equal_inclusive += 1
        elif recorded == exclusive:
            equal_exclusive += 1
        else:
            other += 1
    return {
        "sum_rows": sum_rows,
        "sum_min_is_start": sum_min_is_start,
        "sum_max_is_end": sum_max_is_end,
        "duration_compared": compared,
        "equal_inclusive": equal_inclusive,
        "equal_exclusive": equal_exclusive,
        "other": other,
    }


def _duplicate_counts(rows: list[dict]) -> dict:
    exact = Counter()
    clinical = Counter()
    prescriptions = defaultdict(set)
    for row in rows:
        exact_key = tuple(row["record"].get(column, "") for column in row["columns"])
        exact[(row["hospital"], exact_key)] += 1
        clinical_key = (
            row["hospital"],
            row["person_id"],
            row["episode_id"],
            row["code"],
            row["description"],
            row["start_date"],
            row["start_clock"],
            row["end_date"],
            row["end_clock"],
            row["frequency"],
            row["route"],
        )
        clinical[clinical_key] += 1
        prescriptions[(row["hospital"], row["prescription_id"])].add(row["source_row"])
    exact_groups = sum(1 for count in exact.values() if count > 1)
    exact_rows = sum(count for count in exact.values() if count > 1)
    clinical_groups = sum(1 for count in clinical.values() if count > 1)
    clinical_rows = sum(count for count in clinical.values() if count > 1)
    repeated_prescriptions = sum(1 for source_rows in prescriptions.values() if len(source_rows) > 1)
    return {
        "exact_groups": exact_groups,
        "exact_rows": exact_rows,
        "clinical_groups": clinical_groups,
        "clinical_rows": clinical_rows,
        "repeated_prescriptions": repeated_prescriptions,
    }


def _open_store(rows: list[dict]):
    drug_keys = {(row["vocabulary"], row["code"]) for row in rows if row["code"]}
    for row in rows:
        if row["vocabulary"] == "SNOMED":
            if row["frequency"].isdigit():
                drug_keys.add(("SNOMED", row["frequency"]))
            if row["route"].isdigit():
                drug_keys.add(("SNOMED", row["route"]))
    local_codes = {row["local_code"] for row in rows if row["local_code"]}
    route_codes = {row["route"] for row in rows if row["route"].isdigit()}
    with CACHE_PATH.open("rb") as handle:
        cached = pickle.load(handle)["identity"]
    keys = {tuple(item) for item in cached["keys"]} | drug_keys
    any_codes = set(cached["any_codes"]) | local_codes | route_codes
    print(f"Drug vocabulary keys: {len(drug_keys)}", flush=True)
    return open_vocabulary_index(
        keys=keys,
        any_codes=any_codes,
        exact_names=set(cached["exact_names"]),
        keep_vocabularies=set(cached["keep_vocabularies"]),
        name_vocabularies=set(cached["name_vocabularies"]),
    )


def _drug_targets(analysis: dict) -> list:
    return [concept for concept in analysis["verified"] if concept.domain_id == "Drug"]


def _proposal(analysis: dict) -> str:
    targets = _drug_targets(analysis)
    if not analysis["concepts"]:
        return "code_not_found"
    if analysis["unresolved"] and not targets:
        return "unresolved_target"
    if len(targets) == 1:
        return "single_drug_target_not_approved"
    if len(targets) > 1:
        return "multiple_drug_targets_not_selected"
    return "no_standard_drug_target"


def _multi_label(targets: list) -> str:
    classes = {concept.concept_class_id for concept in targets}
    if classes <= {"Ingredient"} and len(targets) > 1:
        return "possible_combination_ingredients"
    return "needs_more_information"


def _mapping_tables(rows: list[dict], store) -> tuple[list[dict], list[dict], dict]:
    analyses = {}
    for vocabulary, code in sorted({(row["vocabulary"], row["code"]) for row in rows if row["code"]}):
        analyses[(vocabulary, code)] = analyze_code(store, vocabulary, code, "Drug")
    review_rows = []
    multi_rows = []
    summary = {}
    for spec in FILES:
        hospital_rows = [row for row in rows if row["hospital"] == spec["hospital"]]
        codes = sorted({row["code"] for row in hospital_rows if row["code"]})
        counts = Counter(row["code"] for row in hospital_rows)
        found = with_drug = single = multiple = missing_target = classification = rxnorm = extension = 0
        class_counts = Counter()
        mapped_rows = single_rows = multiple_rows = 0
        for code in codes:
            analysis = analyses[(spec["vocabulary"], code)]
            targets = _drug_targets(analysis)
            proposal = _proposal(analysis)
            if analysis["concepts"]:
                found += 1
            if targets:
                with_drug += 1
                mapped_rows += counts[code]
            if len(targets) == 1:
                single += 1
                single_rows += counts[code]
            if len(targets) > 1:
                multiple += 1
                multiple_rows += counts[code]
            if not targets:
                missing_target += 1
            if any(concept.standard_concept == "C" and concept.domain_id == "Drug" for concept in analysis["concepts"]):
                classification += 1
            vocabs = {concept.vocabulary_id for concept in targets}
            if "RxNorm" in vocabs:
                rxnorm += 1
            if "RxNorm Extension" in vocabs:
                extension += 1
            for concept in targets:
                class_counts[concept.concept_class_id] += 1
            selection = analysis["source_selection"]
            source = store.concept(selection["selected_id"]) if selection.get("selected_id") else None
            review_rows.append(
                {
                    "hospital": spec["hospital"],
                    "vocabulary": spec["vocabulary"],
                    "code": code,
                    "rows": counts[code],
                    "proposal": proposal,
                    "source_selection_status": selection["status"],
                    "source_candidate_ids": "|".join(str(concept_id) for concept_id in selection["concept_ids"]),
                    "source_concept_id": "" if source is None else source.concept_id,
                    "source_standard_concept": "" if source is None else source.standard_concept,
                    "source_concept_class": "" if source is None else source.concept_class_id,
                    "source_name": "" if source is None else source.concept_name,
                    "drug_target_count": len(targets),
                    "target_vocabularies": "|".join(sorted(vocabs)),
                    "target_classes": "|".join(sorted(concept.concept_class_id for concept in targets)),
                    "target_names": "|".join(concept.concept_name for concept in targets),
                    "multi_label": _multi_label(targets) if len(targets) > 1 else "",
                }
            )
            if len(targets) > 1:
                for concept in targets:
                    multi_rows.append(
                        {
                            "hospital": spec["hospital"],
                            "code": code,
                            "rows": counts[code],
                            "multi_label": _multi_label(targets),
                            "target_concept_id": concept.concept_id,
                            "vocabulary_id": concept.vocabulary_id,
                            "concept_class_id": concept.concept_class_id,
                            "concept_name": concept.concept_name,
                        }
                    )
        summary[spec["hospital"]] = {
            "rows": len(hospital_rows),
            "codes": len(codes),
            "found": found,
            "with_drug": with_drug,
            "single": single,
            "multiple": multiple,
            "missing_target": missing_target,
            "classification": classification,
            "rxnorm": rxnorm,
            "extension": extension,
            "mapped_rows": mapped_rows,
            "single_rows": single_rows,
            "multiple_rows": multiple_rows,
            "class_counts": class_counts,
        }
    atc_codes = sorted({code for (vocabulary, code) in analyses if vocabulary == "ATC"})
    atc = {
        "codes": len(atc_codes),
        "found": 0,
        "classification": 0,
        "with_drug": 0,
        "rxnorm": 0,
        "extension": 0,
        "multiple": 0,
        "missing_target": 0,
        "unresolved": 0,
    }
    for code in atc_codes:
        analysis = analyses[("ATC", code)]
        targets = _drug_targets(analysis)
        if analysis["concepts"]:
            atc["found"] += 1
        if any(concept.standard_concept == "C" and concept.domain_id == "Drug" for concept in analysis["concepts"]):
            atc["classification"] += 1
        if targets:
            atc["with_drug"] += 1
        vocabs = {concept.vocabulary_id for concept in targets}
        if "RxNorm" in vocabs:
            atc["rxnorm"] += 1
        if "RxNorm Extension" in vocabs:
            atc["extension"] += 1
        if len(targets) > 1:
            atc["multiple"] += 1
        if not targets:
            atc["missing_target"] += 1
        if analysis["unresolved"]:
            atc["unresolved"] += 1
    summary["ATC"] = atc
    return review_rows, multi_rows, summary


def _select_agreed_concept(concepts, store):
    """Use one source concept only when every candidate has the same Maps to targets.

    The lowest concept_id is kept when the candidates agree. Disagreeing
    candidates are not reduced to the first concept.
    """
    current = [concept for concept in concepts if concept.is_current()]
    basis = current or list(concepts)
    if not basis:
        return None, "none", []
    ordered = sorted(basis, key=lambda item: item.concept_id)
    signatures = []
    for concept in ordered:
        signature = tuple(sorted(item.concept_id_2 for item in store.valid_relationships(concept.concept_id, "Maps to")))
        signatures.append(signature)
    candidate_ids = [concept.concept_id for concept in ordered]
    if len(set(signatures)) > 1:
        return None, "ambiguous", candidate_ids
    return ordered[0], "selected", candidate_ids


def _route_frequency(rows: list[dict], store) -> tuple[list[dict], list[dict]]:
    inventory = []
    concept_rows = []
    for spec in FILES:
        for field in ("frequency", "route"):
            values = [row[field] for row in rows if row["hospital"] == spec["hospital"]]
            counts = Counter(values)
            for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
                inventory.append(
                    {
                        "hospital": spec["hospital"],
                        "field": spec[field] if spec[field] else field,
                        "role": field,
                        "value": value,
                        "rows": count,
                    }
                )
            if spec["vocabulary"] != "SNOMED":
                continue
            for value in sorted(counts):
                if not value.isdigit():
                    continue
                concepts = store.concepts_by_code("SNOMED", value)
                chosen, selection_status, candidate_ids = _select_agreed_concept(concepts, store)
                targets = []
                if chosen is not None:
                    targets = [
                        store.concept(item.concept_id_2)
                        for item in store.valid_relationships(chosen.concept_id, "Maps to")
                    ]
                    targets = [concept for concept in targets if concept is not None and concept.is_standard()]
                concept_rows.append(
                    {
                        "hospital": spec["hospital"],
                        "role": field,
                        "code": value,
                        "rows": counts[value],
                        "found": "yes" if selection_status == "selected" else selection_status,
                        "source_candidate_ids": "|".join(str(concept_id) for concept_id in candidate_ids),
                        "source_concept_id": "" if chosen is None else chosen.concept_id,
                        "source_domain": "" if chosen is None else chosen.domain_id,
                        "source_name": "" if chosen is None else chosen.concept_name,
                        "standard_count": len(targets),
                        "standard_domains": "|".join(sorted({concept.domain_id for concept in targets})),
                        "standard_names": "|".join(concept.concept_name for concept in targets),
                    }
                )
    return inventory, concept_rows


def _local_code_hits(rows: list[dict], store) -> dict:
    codes = sorted({row["local_code"] for row in rows if row["local_code"]})
    hits = 0
    for code in codes:
        if store.concepts_by_code_any_vocabulary(code):
            hits += 1
    route_ids = sorted({row["route"] for row in rows if row["hospital"] == "Hospital 1" and row["route"]})
    route_hits = sum(1 for code in route_ids if store.concepts_by_code_any_vocabulary(code))
    return {"local_codes": len(codes), "local_hits": hits, "route_ids": len(route_ids), "route_hits": route_hits}


def _markdown_table(headers: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(value) for value in row) + " |")
    return lines


def write_report(rows, date_counts, duration, duplicates, summary, local_hits, inventory, concept_rows) -> None:
    by_hospital = Counter(row["hospital"] for row in rows)
    lines = [
        "# Evaluación de fuentes para DRUG_EXPOSURE",
        "",
        "Exploración de las tres tablas de prescripciones. El mapeo usado por el ETL está en `documentation/mappings/drug_product_mapping.csv` y `drug_route_mapping.csv`. Este informe conserva la evaluación de las fuentes. Un código con más de un destino estándar no se reduce a un solo ingrediente salvo las 19 combinaciones ATC revisadas.",
        "",
        "Referencia: OMOP CDM v5.4, tabla DRUG_EXPOSURE, https://ohdsi.github.io/CommonDataModel/cdm54.html#drug_exposure.",
        "",
        "`drug_exposure_end_date` es la fecha en la que termina la exposición. Si la fuente no la trae, el CDM permite inferirla a partir del inicio y de una duración, pero esta exploración no infiere ninguna. `verbatim_end_date` es la fecha de fin tal como aparece en la fuente, o queda vacía si no aparece. `days_supply` es el suministro registrado en la prescripción o la dispensación. No se calcula a partir de otras columnas. Una duración de tratamiento, un suministro, una cantidad dispensada, una dosis, una frecuencia y una vía no son el mismo dato.",
        "",
        "Las fechas de fin de prescripción no entraron en VISIT_OCCURRENCE. Que una prescripción termine después de la visita derivada no se trata como un error y no se recorta.",
        "",
        "## Estructura",
        "",
    ]
    structure = []
    for spec in FILES:
        hospital_rows = [row for row in rows if row["hospital"] == spec["hospital"]]
        structure.append([
            spec["hospital"],
            spec["file_name"],
            len(hospital_rows),
            len(hospital_rows[0]["columns"]),
            ", ".join(hospital_rows[0]["columns"]),
        ])
    lines.extend(_markdown_table(["Hospital", "Archivo", "Filas", "Columnas", "Nombres"], structure))
    lines.extend(["", "## Valores ausentes", ""])
    missing_rows = []
    for spec in FILES:
        hospital_rows = [row for row in rows if row["hospital"] == spec["hospital"]]
        for column in hospital_rows[0]["columns"]:
            missing = sum(1 for row in hospital_rows if is_missing(row["record"].get(column)))
            if missing:
                missing_rows.append([spec["hospital"], column, missing, len(hospital_rows)])
    lines.extend(_markdown_table(["Hospital", "Columna", "Ausentes", "Filas"], missing_rows or [["", "", 0, 0]]))
    lines.extend(["", "## Identificadores", ""])
    identifier_rows = []
    for spec in FILES:
        hospital_rows = [row for row in rows if row["hospital"] == spec["hospital"]]
        prescriptions = {row["prescription_id"] for row in hospital_rows}
        identifier_rows.append([
            spec["hospital"],
            len(hospital_rows),
            len(prescriptions),
            len({row["person_id"] for row in hospital_rows}),
            len({row["episode_id"] for row in hospital_rows}),
            len({row["code"] for row in hospital_rows if row["code"]}),
        ])
    lines.extend(_markdown_table(
        ["Hospital", "Filas", "Identificadores de prescripción", "Pacientes", "Episodios", "Códigos"],
        identifier_rows,
    ))
    lines.extend([
        "",
        f"Grupos duplicados exactos, comparando todas las columnas: {duplicates['exact_groups']} grupos y {duplicates['exact_rows']} filas.",
        f"Grupos con el mismo paciente, episodio, código, descripción, fechas, frecuencia y vía: {duplicates['clinical_groups']} grupos y {duplicates['clinical_rows']} filas. No se eliminan.",
        f"Identificadores de prescripción que aparecen en más de una fila: {duplicates['repeated_prescriptions']}. Una prescripción puede contener más de un medicamento. No se parte una fila en varias exposiciones.",
        "",
        "## Fechas",
        "",
    ])
    date_rows = []
    labels = [
        "invalid_start",
        "invalid_end",
        "missing_end",
        "end_before_start",
        "start_before_birth",
        "start_after_death",
        "end_after_death",
        "end_after_derived_visit",
        "start_outside_derived_visit",
        "episode_not_in_visit",
        "episode_person_mismatch",
        "person_not_in_person",
    ]
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        counts = date_counts[hospital]
        date_rows.append([hospital, by_hospital[hospital]] + [counts[label] for label in labels])
    lines.extend(_markdown_table(["Hospital", "Filas"] + labels, date_rows))
    lines.extend([
        "",
        f"En Hospital 1, DiaSumMin y DiaSumMax contienen fechas. De {duration['sum_rows']} filas con alguno de esos campos, {duration['sum_min_is_start']} tienen DiaSumMin igual al inicio y {duration['sum_max_is_end']} tienen DiaSumMax igual al fin. No se leen como dosis.",
        f"`dias_tratamiento` se comparó con las fechas en {duration['duration_compared']} filas. Coincide con el recuento inclusivo en {duration['equal_inclusive']}, con la diferencia sin contar el día final en {duration['equal_exclusive']}, y con otra cifra en {duration['other']}. No se copia a `days_supply`.",
        "",
        "Si una fecha de fin falta, las opciones compatibles con el CDM quedan abiertas y no se aplican: dejar `verbatim_end_date` vacío; no calcular `days_supply`; no igualar el fin al inicio salvo que una revisión diga que la fuente documenta una administración única. `drug_exposure_end_date` es obligatorio, así que el ETL posterior necesita una regla explícita antes de cargar esas filas.",
        "",
        "## Mapeo de medicamentos",
        "",
        "Los concept_id salen del paquete Athena evaluado el 2026-11-29. Un concepto ATC con `standard_concept` C es clasificación y no se propone como `drug_concept_id`. No se inventa concentración, forma, principio activo ni dosis para elegir un RxNorm.",
        "",
    ])
    mapping_rows = []
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        item = summary[hospital]
        mapping_rows.append([
            hospital,
            item["codes"],
            item["rows"],
            item["found"],
            item["with_drug"],
            item["single"],
            item["multiple"],
            item["missing_target"],
            item["classification"],
            item["rxnorm"],
            item["extension"],
            item["mapped_rows"],
            item["single_rows"],
            item["multiple_rows"],
        ])
    lines.extend(_markdown_table(
        ["Hospital", "Códigos", "Filas", "Encontrados", "Con destino Drug", "Un destino", "Varios destinos", "Sin destino Drug", "Fuente ATC clasificación", "Con algún RxNorm", "Con algún RxNorm Extension", "Filas con destino", "Filas con un destino", "Filas con varios destinos"],
        mapping_rows,
    ))
    atc = summary["ATC"]
    lines.extend([
        "",
        f"ATC distinto, uniendo Hospital 1 y Hospital 2: {atc['codes']} códigos, {atc['found']} encontrados, {atc['classification']} con concepto fuente Drug de clasificación, {atc['with_drug']} con al menos un destino estándar Drug, {atc['rxnorm']} con algún destino RxNorm, {atc['extension']} con algún destino RxNorm Extension, {atc['multiple']} con más de un destino y {atc['missing_target']} sin destino estándar Drug. Destinos ausentes de CONCEPT.csv: {atc['unresolved']}.",
        "",
        "Una fila con un solo destino Drug es una propuesta, no un mapeo aprobado. Una fila con varios destinos no genera una exposición por destino.",
        "",
        "Clases de los destinos estándar Drug, contadas por código y hospital:",
        "",
    ])
    class_rows = []
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        for name, count in sorted(summary[hospital]["class_counts"].items()):
            class_rows.append([hospital, name, count])
    lines.extend(_markdown_table(["Hospital", "concept_class_id", "Códigos"], class_rows))
    multi = [row for row in summary["mapping_review"] if row["drug_target_count"] > 1]
    combination = sum(1 for row in multi if row["multi_label"] == "possible_combination_ingredients")
    lines.extend([
        "",
        f"Pares de hospital y código con varios destinos Drug: {len(multi)}. Corresponden a los {summary['ATC']['multiple']} códigos ATC distintos ya contados arriba. {combination} de esos pares tienen solo destinos de clase Ingredient. Es una hipótesis de combinación, no una decisión: la descripción puede nombrar un producto y no cada principio activo. No se elige un destino y no se crea una exposición por destino.",
        "",
        f"Hospital 1 tiene {local_hits['local_codes']} códigos locales y {local_hits['route_ids']} identificadores de vía. No son códigos Athena. Una coincidencia numérica con RxNorm, ICD9CM u otro vocabulario no es un mapeo y no se usa.",
        "",
        "## Vía y frecuencia",
        "",
        "Hospital 1 guarda la frecuencia como texto y la vía como un identificador numérico local. Hospital 2 guarda las dos como texto. Hospital 3 guarda códigos SNOMED. No hay un diccionario local de esos identificadores en los archivos fuente.",
        "",
    ])
    top_rows = []
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        for role in ("frequency", "route"):
            values = [item for item in inventory if item["hospital"] == hospital and item["role"] == role]
            shown = values[:8]
            top_rows.append([
                hospital,
                role,
                len(values),
                "; ".join(f"{item['value'] or '<vacío>'} ({item['rows']})" for item in shown),
            ])
    lines.extend(_markdown_table(["Hospital", "Campo", "Valores distintos", "Más frecuentes"], top_rows))
    snomed = concept_rows
    found = sum(1 for row in snomed if row["found"] == "yes")
    one_standard = sum(1 for row in snomed if row["standard_count"] == 1)
    route_domains = Counter(row["standard_domains"] for row in snomed if row["role"] == "route")
    frequency_domains = Counter(row["standard_domains"] for row in snomed if row["role"] == "frequency")
    lines.extend([
        "",
        f"Códigos SNOMED de frecuencia o vía en Hospital 3: {len(snomed)}. Encontrados en Athena: {found}. Con un destino estándar vigente: {one_standard}.",
        "Dominios de los destinos de frecuencia: " + ", ".join(f"{name} {count}" for name, count in sorted(frequency_domains.items())) + ". Son valores de frecuencia, no dosis.",
        "Dominios de los destinos de vía: " + ", ".join(f"{name} {count}" for name, count in sorted(route_domains.items())) + ". Solo un destino del dominio Route puede proponerse para `route_concept_id`. Los destinos Procedure no se usan como vía.",
        "",
        "## Propuesta de campos",
        "",
        "Una fila fuente produciría una fila. El identificador se asignaría después de ordenar por hospital y fila fuente, desde 1. `drug_type_concept_id` sería 0 porque la fuente no documenta si el registro es una prescripción escrita, una dispensación o una administración. No se asume que el medicamento se administró o se consumió.",
        "",
    ])
    proposals = [
        ["drug_exposure_id", "Nuevo entero, ordenado por hospital y fila fuente."],
        ["person_id", "El identificador original del paciente."],
        ["drug_concept_id", "0 hasta que una revisión apruebe un único destino Drug. Un ATC de clasificación no se usa."],
        ["drug_exposure_start_date", "La fecha de inicio original."],
        ["drug_exposure_start_datetime", "La fecha y la hora cuando hay hora, incluida 00:00:00 si consta. Vacío si no hay hora."],
        ["drug_exposure_end_date", "La fecha de fin original cuando existe. Si falta, no se infiere en esta exploración."],
        ["drug_exposure_end_datetime", "La fecha y la hora de fin cuando hay hora. Vacío si no hay hora."],
        ["verbatim_end_date", "La fecha de fin de la fuente, sin hora. Vacío si la fuente no la trae."],
        ["drug_type_concept_id", "0."],
        ["stop_reason", "Vacío. La fuente no trae un motivo de suspensión."],
        ["refills", "Vacío."],
        ["quantity", "Vacío. La descripción puede contener una cantidad, pero no se extrae."],
        ["days_supply", "Vacío. `dias_tratamiento` no es un suministro dispensado."],
        ["sig", "Vacío. La frecuencia queda en el linaje hasta que se apruebe un concepto."],
        ["route_concept_id", "Vacío hasta que se apruebe el destino de la vía. El texto o el código queda en `route_source_value`."],
        ["lot_number", "Vacío."],
        ["provider_id", "Vacío."],
        ["visit_occurrence_id", "El episodio, que ya es el identificador de la visita."],
        ["visit_detail_id", "Vacío."],
        ["drug_source_value", "El código ATC o SNOMED original."],
        ["drug_source_concept_id", "El concepto fuente vigente cuando el código existe. 0 si no existe."],
        ["route_source_value", "El texto o el código de vía original."],
        ["dose_unit_source_value", "Vacío. No hay una unidad de dosis separada de la descripción."],
    ]
    lines.extend(_markdown_table(["Campo", "Propuesta"], proposals))
    lines.extend([
        "",
        "`drug_lineage.csv` conservaría el hospital, el archivo, la fila, el identificador de prescripción, la descripción, el código local, la terminología, el inicio y el fin con su hora, la vía, la frecuencia, `dias_tratamiento`, DiaSumMin, DiaSumMax, el concepto fuente, los destinos estándar sin elegir cuando hay varios, la evidencia y la limitación.",
        "",
        "## Decisiones que necesitan revisión",
        "",
        "- Aprobar o no cada código con un único destino Drug.",
        "- No generar una exposición por cada destino de un código con varios destinos.",
        "- Confirmar si los destinos que son solo Ingredient representan una combinación.",
        "- Decidir la regla de `drug_exposure_end_date` cuando la fecha de fin falta, sin inventar una duración.",
        "- Decidir si los códigos SNOMED de vía tienen un destino del dominio Route.",
        "- Dejar la frecuencia, la dosis y `dias_tratamiento` fuera de los campos oficiales hasta esa revisión.",
        "- Mantener `drug_type_concept_id` en 0.",
        "",
    ])
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    EXPLORATION_DIR.mkdir(parents=True, exist_ok=True)
    rows = read_drug_rows()
    if len(rows) != 8134:
        raise RuntimeError(f"Expected 8134 medication rows, found {len(rows)}.")
    births, deaths, visits = _load_reference()
    date_counts = {hospital: Counter() for hospital in ("Hospital 1", "Hospital 2", "Hospital 3")}
    for row in rows:
        date_counts[row["hospital"]].update(_date_flags(row, births, deaths, visits))
    duration = _duration_agreement(rows)
    duplicates = _duplicate_counts(rows)
    store = _open_store(rows)
    review_rows, multi_rows, summary = _mapping_tables(rows, store)
    summary["mapping_review"] = review_rows
    inventory, concept_rows = _route_frequency(rows, store)
    local_hits = _local_code_hits(rows, store)
    pd.DataFrame(review_rows).to_csv(EXPLORATION_DIR / "drug_code_mapping_review.csv", index=False)
    pd.DataFrame(multi_rows).to_csv(EXPLORATION_DIR / "drug_multi_target_review.csv", index=False)
    pd.DataFrame(inventory).to_csv(EXPLORATION_DIR / "drug_route_frequency_values.csv", index=False)
    pd.DataFrame(concept_rows).to_csv(EXPLORATION_DIR / "drug_route_frequency_concepts.csv", index=False)
    write_report(rows, date_counts, duration, duplicates, summary, local_hits, inventory, concept_rows)
    print(f"Medication rows: {len(rows)}", flush=True)
    print(f"Wrote {REPORT_PATH.name}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
