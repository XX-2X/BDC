"""Assess source codes against the Athena vocabulary bundle.

This script does not build CONDITION_OCCURRENCE or MEASUREMENT, does not choose
one target when several are valid, and does not invent concept ids.
Run: python scripts/assess_semantics.py
Reuse a finished index: python scripts/assess_semantics.py --reuse-cache
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import pickle
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from person import SOURCE_DIR, is_missing, read_source_csv
from vocabulary import AS_OF_DATE, VocabularyStore, find_vocabulary_zip, self_check_validity

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXPLORATION_DIR = PROJECT_ROOT / "data" / "exploration"
DOCUMENTATION_DIR = PROJECT_ROOT / "documentation"
CACHE_PATH = Path(__import__("os").environ.get("TEMP", ".")) / "bdc_vocab_store.pkl"

TERMINOLOGY_TO_VOCABULARY = {
    "ICD-9-CM": "ICD9CM",
    "ICD-10-CM": "ICD10CM",
    "SNOMED CT": "SNOMED",
}

DIAGNOSIS_FILES = [
    {
        "hospital": "Hospital 1",
        "file_name": "diagnosticos_hospital1.csv",
        "terminology_field": "Codificacion",
        "code_field": "Codigo_diagnostico",
        "description_field": "Descripcion_diagnostico",
        "person_field": "NHC",
        "episode_field": "idEpisodi",
        "timestamp_field": None,
    },
    {
        "hospital": "Hospital 2",
        "file_name": "diagnosticos_hospital2.csv",
        "terminology_field": "terminologia",
        "code_field": "codigo",
        "description_field": "text_diagnostico",
        "person_field": "paciente_id",
        "episode_field": "episodio_id",
        "timestamp_field": "fecha_hora_diagnostico",
    },
    {
        "hospital": "Hospital 3",
        "file_name": "diagnosticos_hospital3.csv",
        "terminology_field": "catalogo",
        "code_field": "codi_dx",
        "description_field": None,
        "person_field": "id_px",
        "episode_field": "id_epi",
        "timestamp_field": None,
    },
]

DRUG_FILES = [
    ("Hospital 1", "farmacos_hospital1.csv", "code_ATC", "ATC"),
    ("Hospital 2", "farmacos_hospital2.csv", "codigo_atc", "ATC"),
    ("Hospital 3", "farmacos_hospital3.csv", "codi_snomed", "SNOMED"),
]

LAB_FILES = [
    ("Hospital 1", "laboratorio_hospital1.csv", "codigo_local_lab", "Unidades", "local"),
    ("Hospital 2", "laboratorio_hospital2.csv", "analitica_loinc", "unidad_lab", "loinc"),
    ("Hospital 3", "laboratorio_hospital3.csv", "idreflab_local", "uni_lab", "local"),
]

VITAL_FILES = [
    ("Hospital 1", "signos_vitales_hospital1.csv", "codigo_nebraska_sv", "Nebraska Lexicon"),
    ("Hospital 2", "signos_vitales_hospital2.csv", "signo_vital_local", ""),
    ("Hospital 3", "signos_vitales_hospital3.csv", "snomed_sv", "SNOMED"),
]

VITAL_SEARCH = {
    "PRESN_DIA": ["diastolic blood pressure"],
    "PRESN_SIS": ["systolic blood pressure"],
    "FREC_RESP": ["respiratory rate"],
    "PULSIOX": ["oxygen saturation"],
    "TEMP_AXI": ["axillary temperature", "temperature of axilla"],
    "PESO": ["body weight"],
    "TALLA": ["body height"],
}

REQUESTED_VOCABULARIES = [
    "SNOMED",
    "ICD9CM",
    "ICD10CM",
    "LOINC",
    "UCUM",
    "Type Concept",
    "Visit",
    "ATC",
    "RxNorm",
    "RxNorm Extension",
    "Nebraska Lexicon",
    "Gender",
    "Race",
    "Ethnicity",
]

STOPWORDS = {
    "the", "of", "and", "or", "with", "for", "from", "to", "in", "on", "by",
    "de", "la", "el", "los", "las", "del", "al", "por", "con", "una", "uno", "un", "en", "que",
}

FOCUS_LABEL = {
    "Condition": "CONDITION",
    "Drug": "DRUG",
    "Measurement": "MEASUREMENT",
}

TYPE_VOCABULARIES = (
    "Type Concept",
    "Condition Type",
    "Death Type",
    "Drug Type",
    "Meas Type",
    "Visit Type",
)

INSPECTED_DESCRIPTION_CODES = (("SNOMED", "21107000"), ("SNOMED", "127348004"))
INSPECTED_MAP_CODES = (
    ("ICD9CM", "V45.82"),
    ("ICD10CM", "Z95.0"),
    ("ICD10CM", "Z87.440"),
    ("ICD10CM", "Z86.73"),
)
PROVENANCE_NAME_HINTS = ("ehr", "claim", "registry", "death certificate", "dispensing", "prescription")


def text_or_blank(value) -> str:
    if is_missing(value):
        return ""
    return str(value).strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, quoting=csv.QUOTE_NONNUMERIC, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "" if row.get(key) is None else row.get(key) for key in header})


def normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(character for character in folded if not unicodedata.combining(character))
    folded = folded.casefold()
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return " ".join(folded.split())


def content_tokens(text: str) -> set[str]:
    return {token for token in normalize(text).split() if len(token) >= 4 and token not in STOPWORDS}


def close_to_any(normalized: str, own_norms: set[str]) -> bool:
    for other in own_norms:
        if not normalized or not other:
            continue
        short, long = (normalized, other) if len(normalized) <= len(other) else (other, normalized)
        if len(short) < 12:
            continue
        if short in long and len(short) / len(long) >= 0.6:
            return True
    return False


def lexical_close(normalized: str, own_norms: set[str]) -> bool:
    """Near-copy of an official name. This is lexical similarity, not a clinical check."""
    source_tokens = set(normalized.split())
    for other in own_norms:
        if not other:
            continue
        if difflib.SequenceMatcher(None, normalized, other).ratio() >= 0.90:
            return True
        other_tokens = set(other.split())
        if source_tokens and other_tokens:
            union = source_tokens | other_tokens
            if len(source_tokens & other_tokens) / len(union) >= 0.75:
                return True
        only_source = source_tokens - other_tokens
        only_other = other_tokens - source_tokens
        if len(only_source) == 1 and len(only_other) == 1:
            left = next(iter(only_source))
            right = next(iter(only_other))
            if len(left) >= 4 and len(right) >= 4 and (left.startswith(right) or right.startswith(left)):
                return True
    return False


def classify_description(description: str, own_texts: list[str], other_names: dict[str, set[tuple[str, str]]], own_key: tuple[str, str]) -> tuple[str, str]:
    """Classify one source description. This is a review flag, not a clinical verdict."""
    if not description.strip():
        return "missing", ""
    normalized = normalize(description)
    own_norms = {normalize(text) for text in own_texts if text and normalize(text)}
    if normalized and normalized in own_norms:
        return "compatible", "exact name or synonym"
    if close_to_any(normalized, own_norms):
        return "compatible", "close string containment"
    own_tokens: set[str] = set()
    for text in own_norms:
        own_tokens |= content_tokens(text)
    source_tokens = content_tokens(description)
    if len(source_tokens) >= 2 and source_tokens <= own_tokens:
        return "compatible", "source tokens are contained in the official name or a synonym"
    if lexical_close(normalized, own_norms):
        return "lexical_similarity", "wording is close to the official name or a synonym; an exact match with another concept name is not treated as a contradiction"
    matches = other_names.get(normalized, set())
    other_matches = sorted(item for item in matches if item != own_key)
    if other_matches:
        shown = "; ".join(f"{vocabulary_id} {code}" for vocabulary_id, code in other_matches[:6])
        return "possible_semantic_mismatch", f"description equals another indexed concept and is not lexically close to this code: {shown}"
    if len(source_tokens) >= 2 and not (source_tokens & own_tokens):
        return "uncertain", "no content-token overlap with the official name or synonyms; left for review because language or abbreviation can explain a different string"
    return "uncertain", "string differs and there is not enough evidence to call it a contradiction"


def _self_check_classifier() -> None:
    own = ["Dependence on renal dialysis"]
    own_key = ("SNOMED", "21107000")
    other = {
        normalize("History of allergy"): {("SNOMED", "999")},
        normalize("Personal history of colonic polyps"): {("ICD9CM", "V12.72")},
    }
    assert classify_description("Dependence on renal dialysis", own, other, own_key)[0] == "compatible"
    assert classify_description("", own, other, own_key)[0] == "missing"
    assert classify_description("History of allergy", own, {}, own_key)[0] == "uncertain"
    assert classify_description("Renal dialysis catheter", own, {}, own_key)[0] == "uncertain"
    assert classify_description("Antecedents de neoplàsia maligna", own, {}, own_key)[0] == "uncertain"
    mismatch = classify_description("History of allergy", own, other, own_key)
    assert mismatch[0] == "possible_semantic_mismatch" and "999" in mismatch[1]
    polyps = classify_description(
        "Personal history of colonic polyps",
        ["Personal history of colon polyps"],
        other,
        ("ICD10CM", "Z86.010"),
    )
    assert polyps[0] == "lexical_similarity"
    _self_check_source_selection()


class _ConceptId:
    def __init__(self, concept_id: int):
        self.concept_id = concept_id


def _self_check_source_selection() -> None:
    """Several source concepts are not collapsed by their position in a dict."""
    agreed = {
        "concepts": [_ConceptId(20), _ConceptId(10)],
        "basis_ids": {10, 20},
        "target_rows": [
            {"source_concept_id": 20, "relationship_id": "Maps to", "target_concept_id": 5, "counts_as_valid_standard": "yes", "target_domain_id": "Condition"},
            {"source_concept_id": 10, "relationship_id": "Maps to", "target_concept_id": 5, "counts_as_valid_standard": "yes", "target_domain_id": "Condition"},
        ],
    }
    agreed_result = select_source_concepts(agreed)
    assert agreed_result["status"] == "selected" and agreed_result["selected_id"] == 10
    disagreed = {
        "concepts": [_ConceptId(10), _ConceptId(20)],
        "basis_ids": {10, 20},
        "target_rows": [
            {"source_concept_id": 10, "relationship_id": "Maps to", "target_concept_id": 5, "counts_as_valid_standard": "yes", "target_domain_id": "Condition"},
            {"source_concept_id": 20, "relationship_id": "Maps to", "target_concept_id": 6, "counts_as_valid_standard": "yes", "target_domain_id": "Condition"},
        ],
    }
    disagreed_result = select_source_concepts(disagreed)
    assert disagreed_result["status"] == "ambiguous" and disagreed_result["selected_id"] is None


def load_records(file_name: str) -> list[dict]:
    frame = read_source_csv(SOURCE_DIR / file_name)
    return frame.to_dict("records")


def target_row(source, relationship_id: str, target, counts: bool, target_id: int | None = None) -> dict:
    return {
        "source_concept_id": source.concept_id,
        "source_is_current": "yes" if source.is_current() else "no",
        "relationship_id": relationship_id,
        "target_concept_id": target.concept_id if target is not None else target_id,
        "target_found": "yes" if target is not None else "no",
        "target_name": target.concept_name if target is not None else "",
        "target_domain_id": target.domain_id if target is not None else "",
        "target_vocabulary_id": target.vocabulary_id if target is not None else "",
        "target_standard_concept": target.standard_concept if target is not None else "",
        "target_invalid_reason": target.invalid_reason if target is not None else "",
        "counts_as_valid_standard": "yes" if counts else "no",
    }


def collect_targets(store: VocabularyStore, concepts: list) -> tuple[list, list, int, list[dict]]:
    verified = []
    seen = set()
    unresolved = []
    unresolved_seen = set()
    value_count = 0
    rows = []
    for concept in sorted(concepts, key=lambda item: item.concept_id):
        maps = store.valid_relationships(concept.concept_id, "Maps to")
        if not maps and concept.is_standard():
            if concept.concept_id not in seen:
                seen.add(concept.concept_id)
                verified.append(concept)
            rows.append(target_row(concept, "standard concept without Maps to", concept, True))
        for relationship in maps:
            target = store.concept(relationship.concept_id_2)
            counts = False
            if target is None:
                if relationship.concept_id_2 not in unresolved_seen:
                    unresolved_seen.add(relationship.concept_id_2)
                    unresolved.append(relationship.concept_id_2)
            elif target.is_standard():
                counts = True
                if target.concept_id not in seen:
                    seen.add(target.concept_id)
                    verified.append(target)
            rows.append(target_row(concept, "Maps to", target, counts, relationship.concept_id_2))
        for relationship in store.valid_relationships(concept.concept_id, "Maps to value"):
            value_count += 1
            target = store.concept(relationship.concept_id_2)
            rows.append(target_row(concept, "Maps to value", target, False, relationship.concept_id_2))
    return verified, unresolved, value_count, rows


def select_source_concepts(analysis: dict) -> dict:
    """Pick a source concept only when every candidate has the same targets.

    The lowest concept_id is stored when several current concepts agree.
    Disagreeing candidates are not reduced to one id.
    """
    concepts = [
        concept
        for concept in analysis.get("concepts", [])
        if concept.concept_id in analysis.get("basis_ids", set())
    ]
    concepts.sort(key=lambda item: item.concept_id)
    if not concepts:
        return {"status": "none", "concept_ids": [], "selected_id": None}
    signatures = []
    for concept in concepts:
        signature = frozenset(
            (
                row["relationship_id"],
                row["target_concept_id"],
                row["counts_as_valid_standard"],
                row["target_domain_id"],
            )
            for row in analysis.get("target_rows", [])
            if row["source_concept_id"] == concept.concept_id
        )
        signatures.append(signature)
    concept_ids = [concept.concept_id for concept in concepts]
    if len(set(signatures)) > 1:
        return {"status": "ambiguous", "concept_ids": concept_ids, "selected_id": None}
    return {"status": "selected", "concept_ids": concept_ids, "selected_id": concept_ids[0]}


def analyze_code(store: VocabularyStore, vocabulary_id: str, concept_code: str, focus_domain: str) -> dict:
    concepts = store.concepts_by_code(vocabulary_id, concept_code)
    if not concepts:
        return {
            "concepts": [],
            "verified": [],
            "unresolved": [],
            "target_rows": [],
            "value_count": 0,
            "disposition": "NOT_FOUND",
            "domains": [],
            "flags": ["not_found"],
            "basis_ids": set(),
            "source_selection": {"status": "none", "concept_ids": [], "selected_id": None},
        }
    current = [concept for concept in concepts if concept.is_current()]
    basis = current or list(concepts)
    verified, unresolved, value_count, target_rows = collect_targets(store, basis)
    used_historical = False
    if current and not verified and not unresolved:
        historical = [concept for concept in concepts if not concept.is_current()]
        historical_verified, historical_unresolved, historical_values, historical_rows = collect_targets(store, historical)
        if historical_verified or historical_unresolved:
            basis = historical
            verified, unresolved, value_count, target_rows = (
                historical_verified,
                historical_unresolved,
                historical_values,
                historical_rows,
            )
            used_historical = True
    basis_ids = {concept.concept_id for concept in basis}
    for row in target_rows:
        row["used_for_disposition"] = "yes" if row["source_concept_id"] in basis_ids else "no"
    domains = sorted({concept.domain_id for concept in verified})
    focus = FOCUS_LABEL[focus_domain]
    if unresolved and not verified:
        disposition = "UNRESOLVED_TARGET"
    elif not verified:
        disposition = "NO_VALID_STANDARD_TARGET"
    elif domains == [focus_domain] and len(verified) == 1:
        disposition = f"SINGLE_{focus}_TARGET"
    elif domains == [focus_domain]:
        disposition = f"MULTIPLE_{focus}_TARGETS"
    elif focus_domain in domains:
        disposition = "MIXED_DOMAIN"
    else:
        disposition = "NON_FOCUS_ONLY"
    flags = []
    if any(concept.is_standard() and concept.domain_id == focus_domain for concept in concepts):
        flags.append("standard_focus_domain")
    if "standard_focus_domain" not in flags and any(concept.domain_id == focus_domain for concept in verified):
        flags.append("nonstandard_with_focus_map")
    if any(concept.domain_id != focus_domain for concept in verified) or any(
        concept.is_standard() and concept.domain_id != focus_domain for concept in concepts
    ):
        flags.append("other_domain")
    if len(verified) > 1:
        flags.append("multiple_valid_targets")
    if value_count:
        flags.append("has_maps_to_value")
    if any(not concept.is_current() for concept in concepts):
        flags.append("deprecated_or_invalid")
    if disposition == "NO_VALID_STANDARD_TARGET":
        flags.append("no_valid_mapping")
    if disposition == "UNRESOLVED_TARGET":
        flags.append("unresolved_target")
    if used_historical:
        flags.append("historical_map_used")
    elif not current:
        flags.append("historical_only")
    condition_by_source = {}
    for concept in basis:
        target_ids = {
            row["target_concept_id"]
            for row in target_rows
            if row["source_concept_id"] == concept.concept_id
            and row["counts_as_valid_standard"] == "yes"
            and row["target_domain_id"] == focus_domain
        }
        condition_by_source[concept.concept_id] = target_ids
    target_sets = {frozenset(ids) for ids in condition_by_source.values()}
    if len(basis) > 1 and len(target_sets) > 1:
        flags.append("source_concept_ambiguity")
    elif any(len(ids) > 1 for ids in condition_by_source.values()):
        flags.append("official_one_to_many")
    if unresolved and verified:
        flags.append("partially_resolved_mapping")
    selection = select_source_concepts(
        {
            "concepts": concepts,
            "target_rows": target_rows,
            "basis_ids": basis_ids,
        }
    )
    if selection["status"] == "ambiguous" and "source_concept_ambiguity" not in flags:
        flags.append("source_concept_ambiguity")
    return {
        "concepts": concepts,
        "verified": verified,
        "unresolved": unresolved,
        "target_rows": target_rows,
        "value_count": value_count,
        "disposition": disposition,
        "domains": domains,
        "flags": flags,
        "basis_ids": basis_ids,
        "source_selection": selection,
    }


def assignment_plan(analysis: dict | None, disposition: str) -> dict:
    """Decide how many CONDITION_OCCURRENCE rows a diagnosis code would produce.

    This is a count for review. It does not write the clinical table.
    """
    empty = {
        "route": disposition.lower() if disposition else "review_domain_unclear",
        "output_rows": 0,
        "possible_rows": 0,
        "review": "yes",
        "condition_target_ids": "",
        "other_target_ids": "",
    }
    if analysis is None:
        if disposition == "MISSING_CODE":
            empty["route"] = "review_missing_code"
        elif disposition == "UNKNOWN_TERMINOLOGY":
            empty["route"] = "review_unknown_terminology"
        elif disposition == "NOT_FOUND":
            empty["route"] = "review_code_not_found"
        return empty
    if disposition in ("MISSING_CODE", "UNKNOWN_TERMINOLOGY"):
        empty["route"] = "review_missing_code" if disposition == "MISSING_CODE" else "review_unknown_terminology"
        return empty
    condition = [concept for concept in analysis["verified"] if concept.domain_id == "Condition"]
    other = [concept for concept in analysis["verified"] if concept.domain_id != "Condition"]
    condition_ids = joined(concept.concept_id for concept in condition)
    other_ids = joined(concept.concept_id for concept in other)
    ambiguous = "source_concept_ambiguity" in analysis["flags"]
    if disposition == "NOT_FOUND":
        return {**empty, "route": "review_code_not_found"}
    if disposition == "UNRESOLVED_TARGET":
        return {**empty, "route": "review_unresolved_target", "other_target_ids": other_ids}
    if ambiguous:
        return {
            "route": "review_source_ambiguity",
            "output_rows": 0,
            "possible_rows": len(condition),
            "review": "yes",
            "condition_target_ids": condition_ids,
            "other_target_ids": other_ids,
        }
    if disposition in ("SINGLE_CONDITION_TARGET", "MULTIPLE_CONDITION_TARGETS"):
        return {
            "route": "condition_targets",
            "output_rows": len(condition),
            "possible_rows": len(condition),
            "review": "no",
            "condition_target_ids": condition_ids,
            "other_target_ids": other_ids,
        }
    if disposition == "MIXED_DOMAIN":
        return {
            "route": "condition_targets_mixed_domain",
            "output_rows": len(condition),
            "possible_rows": len(condition),
            "review": "no",
            "condition_target_ids": condition_ids,
            "other_target_ids": other_ids,
        }
    if disposition == "NON_FOCUS_ONLY":
        return {
            "route": "auxiliary_non_condition",
            "output_rows": 0,
            "possible_rows": 0,
            "review": "no",
            "condition_target_ids": "",
            "other_target_ids": other_ids,
        }
    current = [concept for concept in analysis["concepts"] if concept.is_current()]
    basis = current or list(analysis["concepts"])
    domains = {concept.domain_id for concept in basis}
    if disposition == "NO_VALID_STANDARD_TARGET" and domains == {"Condition"}:
        return {
            "route": "unmapped_condition_concept_0",
            "output_rows": 1,
            "possible_rows": 1,
            "review": "no",
            "condition_target_ids": "0",
            "other_target_ids": "",
        }
    if disposition == "NO_VALID_STANDARD_TARGET" and domains and "Condition" not in domains:
        return {
            "route": "auxiliary_source_domain_not_condition",
            "output_rows": 0,
            "possible_rows": 0,
            "review": "no",
            "condition_target_ids": "",
            "other_target_ids": "",
        }
    return {
        "route": "review_domain_unclear",
        "output_rows": 0,
        "possible_rows": len(condition),
        "review": "yes",
        "condition_target_ids": condition_ids,
        "other_target_ids": other_ids,
    }


def maps_to_gap(store: VocabularyStore, analysis: dict) -> dict:
    """Explain a code that has Maps to value and no standard Maps to target."""
    concepts = analysis["concepts"]
    maps_to = []
    maps_to_value = []
    for concept in concepts:
        for relationship in store.relationships_from(concept.concept_id):
            if relationship.relationship_id == "Maps to":
                maps_to.append((concept, relationship))
            elif relationship.relationship_id == "Maps to value":
                maps_to_value.append((concept, relationship))
    reasons = []
    detail_rows = []
    current_maps = [(concept, relationship) for concept, relationship in maps_to if relationship.is_current(store.as_of)]
    if not maps_to:
        reasons.append("no_maps_to_relationship")
    elif not current_maps:
        reasons.append("maps_to_not_current")
        for _concept, relationship in maps_to:
            if relationship.invalid_reason:
                reasons.append("maps_to_invalid_reason")
            elif relationship.valid_start_date > store.as_of:
                reasons.append("maps_to_future_start")
            elif relationship.valid_end_date < store.as_of:
                reasons.append("maps_to_expired")
    else:
        for _concept, relationship in current_maps:
            target = store.concept(relationship.concept_id_2)
            if target is None:
                reasons.append("target_absent")
            elif not target.is_current(store.as_of):
                reasons.append("target_invalid")
            elif target.standard_concept != "S":
                reasons.append("target_not_standard")
            else:
                reasons.append("other")
    if maps_to and not any(concept.is_current() for concept, _relationship in maps_to):
        reasons.append("historical_source_only")
    priority = [
        "no_maps_to_relationship",
        "maps_to_not_current",
        "target_absent",
        "target_invalid",
        "target_not_standard",
        "historical_source_only",
        "other",
    ]
    primary = next((name for name in priority if name in reasons), "other")
    for concept, relationship in maps_to + maps_to_value:
        target = store.concept(relationship.concept_id_2)
        detail_rows.append({
            "source_concept_id": concept.concept_id,
            "source_is_current": "yes" if concept.is_current() else "no",
            "source_domain_id": concept.domain_id,
            "relationship_id": relationship.relationship_id,
            "relationship_invalid_reason": relationship.invalid_reason,
            "relationship_valid_start_date": relationship.valid_start_date,
            "relationship_valid_end_date": relationship.valid_end_date,
            "relationship_is_current": "yes" if relationship.is_current(store.as_of) else "no",
            "target_concept_id": relationship.concept_id_2,
            "target_found": "yes" if target is not None else "no",
            "target_name": target.concept_name if target is not None else "",
            "target_domain_id": target.domain_id if target is not None else "",
            "target_vocabulary_id": target.vocabulary_id if target is not None else "",
            "target_standard_concept": target.standard_concept if target is not None else "",
            "target_invalid_reason": target.invalid_reason if target is not None else "",
            "target_is_current": "yes" if target is not None and target.is_current() else "no",
        })
    return {
        "primary": primary,
        "reasons": sorted(set(reasons)),
        "detail_rows": detail_rows,
    }


def relationship_accounting(store: VocabularyStore) -> Counter:
    """Count stored Maps to rows by currency, including targets absent from CONCEPT.csv."""
    counts = Counter()
    for relationships in store._relationships.values():
        for relationship in relationships:
            if relationship.relationship_id != "Maps to":
                continue
            counts["maps_to_stored"] += 1
            if relationship.invalid_reason:
                counts["maps_to_invalid_reason"] += 1
            elif relationship.valid_start_date > store.as_of:
                counts["maps_to_future_start"] += 1
            elif relationship.valid_end_date < store.as_of:
                counts["maps_to_expired"] += 1
            elif relationship.is_current(store.as_of):
                counts["maps_to_current"] += 1
                if store.concept(relationship.concept_id_2) is None:
                    counts["current_maps_to_target_absent"] += 1
            else:
                counts["maps_to_not_current_other"] += 1
    return counts


def joined(values) -> str:
    return "; ".join(str(value) for value in values)


def code_rows_for(analysis: dict, vocabulary_id: str, concept_code: str, hospitals: str, row_count: int) -> list[dict]:
    shared = {
        "vocabulary_id": vocabulary_id,
        "concept_code": concept_code,
        "hospitals": hospitals,
        "row_count": row_count,
        "disposition": analysis["disposition"],
        "valid_standard_target_count": len(analysis["verified"]),
        "target_concept_ids": joined(concept.concept_id for concept in analysis["verified"]),
        "target_names": joined(concept.concept_name for concept in analysis["verified"]),
        "target_domains": joined(analysis["domains"]),
        "unresolved_target_ids": joined(analysis["unresolved"]),
        "flags": joined(analysis["flags"]),
    }
    if not analysis["concepts"]:
        return [{
            **shared,
            "source_concept_id": "",
            "concept_name": "",
            "domain_id": "",
            "standard_concept": "",
            "concept_class_id": "",
            "invalid_reason": "",
            "valid_end_date": "",
            "is_current": "",
        }]
    rows = []
    for concept in sorted(analysis["concepts"], key=lambda item: item.concept_id):
        rows.append({
            **shared,
            "source_concept_id": concept.concept_id,
            "concept_name": concept.concept_name,
            "domain_id": concept.domain_id,
            "standard_concept": concept.standard_concept,
            "concept_class_id": concept.concept_class_id,
            "invalid_reason": concept.invalid_reason,
            "valid_end_date": concept.valid_end_date,
            "is_current": "yes" if concept.is_current() else "no",
        })
    return rows


def flatten_targets(analysis: dict, vocabulary_id: str, concept_code: str) -> list[dict]:
    rows = []
    for row in analysis["target_rows"]:
        rows.append({"vocabulary_id": vocabulary_id, "concept_code": concept_code, **row})
    return rows


CODE_HEADER = [
    "vocabulary_id", "concept_code", "hospitals", "row_count", "source_concept_id", "concept_name",
    "domain_id", "standard_concept", "concept_class_id", "invalid_reason", "valid_end_date", "is_current",
    "disposition", "valid_standard_target_count", "target_concept_ids", "target_names", "target_domains",
    "unresolved_target_ids", "flags",
]
TARGET_HEADER = [
    "vocabulary_id", "concept_code", "source_concept_id", "source_is_current", "used_for_disposition",
    "relationship_id", "target_concept_id", "target_found", "target_name", "target_domain_id",
    "target_vocabulary_id", "target_standard_concept", "target_invalid_reason", "counts_as_valid_standard",
]


def percent(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "0.0"
    return f"{(100 * numerator) / denominator:.1f}"


def markdown_table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return lines


def write_provenance(store: VocabularyStore, zip_path: Path, digest: str) -> None:
    versions = {row["vocabulary_id"]: row for row in store.vocabularies}
    modified = datetime.fromtimestamp(zip_path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Procedencia del vocabulario Athena",
        "",
        "Paquete local usado por la evaluación semántica. Los ficheros de vocabulario no se redistribuyen y no se adjuntan a la revisión.",
        "",
        f"- Archivo: `{zip_path.name}`",
        f"- Tamaño: {zip_path.stat().st_size} bytes",
        f"- SHA-256: `{digest}`",
        f"- Fecha de archivo en disco: {modified}",
        f"- Fecha de validez usada al leer relaciones y conceptos: {AS_OF_DATE[:4]}-{AS_OF_DATE[4:6]}-{AS_OF_DATE[6:]}",
    ]
    previous = sorted((PROJECT_ROOT / "data" / "vocabulary" / "previous").glob("*.zip"))
    if previous:
        lines.append(f"- Paquete anterior conservado y no usado en esta evaluación: `{previous[-1].name}`.")
    lines.extend([
        "- El nombre del archivo indica un paquete Athena `vocabulary_download_v5`. La fila CDM de `VOCABULARY.csv` tiene su propia etiqueta de versión y no cambia el CDM v5.4 del proyecto.",
        "- UCUM, Visit y Type Concept no aparecen como casillas en la página de descarga. Athena los incluye en todos los paquetes. Su presencia se comprueba en `VOCABULARY.csv` y en el recuento de filas de `CONCEPT.csv`.",
        "- Una relación o un concepto vigente tiene `invalid_reason` vacío, `valid_start_date` menor o igual que la fecha de validez y `valid_end_date` mayor o igual que esa fecha. Un destino estándar válido tiene además `standard_concept` = S y el concepto vigente.",
        "- `concept_code` se conserva como texto. No se ha convertido ningún código a número.",
        "",
        "## Vocabularios pedidos",
        "",
    ])
    requested_rows = []
    for vocabulary_id in REQUESTED_VOCABULARIES:
        meta = versions.get(vocabulary_id)
        requested_rows.append([
            vocabulary_id,
            "sí" if meta else "no",
            meta.get("vocabulary_version", "") if meta else "",
            store.vocabulary_row_counts.get(vocabulary_id, 0),
        ])
    lines.extend(markdown_table(["vocabulary_id", "En el paquete", "Versión", "Filas en CONCEPT"], requested_rows))
    rxnorm = versions.get("RxNorm")
    if rxnorm:
        rxnorm_note = (
            f"RxNorm está en el paquete: {rxnorm.get('vocabulary_version', '')}, "
            f"{store.vocabulary_row_counts.get('RxNorm', 0)} filas en CONCEPT. "
            "Un destino `Maps to` cuyo concepto no está en `CONCEPT.csv` se conserva sin nombre y sin dominio. No se ha inventado el concepto de destino."
        )
    else:
        rxnorm_note = (
            "RxNorm no está en este paquete. Los destinos de `Maps to` cuyo concepto no está en `CONCEPT.csv` quedan como identificadores sin nombre y sin dominio. No se ha inventado el concepto de destino."
        )
    absent = [name for name in ("CPT4", "NDC", "HCPCS", "ICD9Proc") if name not in versions]
    absent_note = (
        ", ".join(absent) + " no están en `VOCABULARY.csv`."
        if absent
        else "CPT4, NDC, HCPCS e ICD9Proc están en `VOCABULARY.csv`."
    )
    lines.extend([
        "",
        rxnorm_note,
        "",
        absent_note,
        "",
        "## Todos los vocabularios del paquete",
        "",
    ])
    all_rows = []
    for vocabulary_id in sorted(versions):
        meta = versions[vocabulary_id]
        all_rows.append([
            vocabulary_id,
            meta.get("vocabulary_version", ""),
            store.vocabulary_row_counts.get(vocabulary_id, 0),
        ])
    lines.extend(markdown_table(["vocabulary_id", "Versión", "Filas en CONCEPT"], all_rows))
    lines.extend([
        "",
        "Las licencias de SNOMED CT, LOINC, RxNorm, RxNorm Extension y del resto de fuentes siguen siendo las de cada editor. El paquete se usa solo para esta evaluación local.",
        "",
        f"Filas mal formadas vistas durante la lectura: {dict(store.malformed_rows) or 'ninguna'}.",
        "",
    ])
    (DOCUMENTATION_DIR / "vocabulary_provenance.md").write_text("\n".join(lines), encoding="utf-8")


INDEX_CONFIGURATION = {
    "relationships": ["Maps to", "Maps to value"],
    "resolve_missing_targets": True,
    "synonyms": True,
    "validity": "invalid_reason empty and valid_start <= as_of <= valid_end",
}


def cache_identity(
    zip_path: Path,
    keys: set,
    any_codes: set,
    exact_names: set,
    keep_vocabularies: set,
    name_vocabularies: set,
) -> dict:
    """Identity checked before a pickled index may be reused."""
    return {
        "sha256": sha256_file(zip_path),
        "as_of": AS_OF_DATE,
        "keys": sorted(keys),
        "any_codes": sorted(any_codes),
        "exact_names": sorted(exact_names),
        "keep_vocabularies": sorted(keep_vocabularies),
        "name_vocabularies": sorted(name_vocabularies),
        "index_configuration": dict(INDEX_CONFIGURATION),
    }


def _identity_covers(cached: dict, requested: dict) -> bool:
    if cached.get("sha256") != requested["sha256"]:
        return False
    if cached.get("as_of") != requested["as_of"]:
        return False
    if cached.get("index_configuration") != requested["index_configuration"]:
        return False
    for name in ("keys", "any_codes", "exact_names", "keep_vocabularies", "name_vocabularies"):
        if not set(requested[name]).issubset(cached.get(name, [])):
            return False
    return True


def open_vocabulary_index(
    keys: set,
    any_codes: set,
    exact_names: set,
    keep_vocabularies: set,
    name_vocabularies: set,
) -> VocabularyStore:
    """Load the Athena index. Reuse the cache only when its identity matches."""
    zip_path = find_vocabulary_zip()
    identity = cache_identity(zip_path, keys, any_codes, exact_names, keep_vocabularies, name_vocabularies)
    if CACHE_PATH.is_file():
        with CACHE_PATH.open("rb") as handle:
            payload = pickle.load(handle)
        cached_identity = payload.get("identity") if isinstance(payload, dict) else None
        if cached_identity and _identity_covers(cached_identity, identity):
            print(f"Reusing vocabulary index {CACHE_PATH}", flush=True)
            print(
                "Cache identity matches SHA-256, evaluation date, requested codes, and index configuration.",
                flush=True,
            )
            return payload["store"]
        print(
            "Vocabulary cache does not match the package, evaluation date, requested codes, or index configuration. Rebuilding.",
            flush=True,
        )
    else:
        print("No vocabulary cache. Building the index.", flush=True)

    store = VocabularyStore(zip_path, as_of=AS_OF_DATE)
    print("Loading vocabulary metadata", flush=True)
    store.load_metadata()
    print("Indexing requested concepts", flush=True)
    store.index_concepts(
        keys=keys,
        any_codes=any_codes,
        keep_vocabularies=keep_vocabularies,
        exact_names=exact_names,
        name_vocabularies=name_vocabularies,
    )
    relationship_ids = set()
    for vocabulary_id, concept_code in keys:
        for concept in store.concepts_by_code(vocabulary_id, concept_code):
            relationship_ids.add(concept.concept_id)
    print(f"Indexing Maps to relationships for {len(relationship_ids)} concepts", flush=True)
    store.index_relationships(relationship_ids)
    missing_targets = set()
    absent_targets = []
    for concept_id in relationship_ids:
        source = store.concept(concept_id)
        for relationship in store.relationships_from(concept_id):
            if relationship.is_current() and store.concept(relationship.concept_id_2) is None:
                missing_targets.add(relationship.concept_id_2)
                if relationship.relationship_id == "Maps to":
                    absent_targets.append((source, relationship.concept_id_2))
    if missing_targets:
        print(f"Resolving {len(missing_targets)} mapping targets", flush=True)
        store.index_concept_ids(missing_targets)
    still_absent = []
    for source, target_id in absent_targets:
        if store.concept(target_id) is None and source is not None:
            still_absent.append(
                f"{source.vocabulary_id} {source.concept_code} ({source.domain_id}, concept_id {source.concept_id}) -> {target_id}"
            )
    if still_absent:
        print("Maps to targets absent from CONCEPT.csv:", flush=True)
        for line in sorted(set(still_absent)):
            print(f"  {line}", flush=True)
    print("Indexing synonyms", flush=True)
    synonym_ids = store.index_synonyms(relationship_ids, exact_names)
    extra_ids = {concept_id for concept_id in synonym_ids if store.concept(concept_id) is None}
    if extra_ids:
        print(f"Resolving {len(extra_ids)} synonym search concepts", flush=True)
        store.index_concept_ids(extra_ids)
    with CACHE_PATH.open("wb") as handle:
        pickle.dump({"identity": identity, "store": store}, handle, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"Vocabulary index cached at {CACHE_PATH}", flush=True)
    return store


def main() -> int:
    self_check_validity()
    _self_check_classifier()
    EXPLORATION_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = find_vocabulary_zip()
    print("Hashing vocabulary package", flush=True)
    digest = sha256_file(zip_path)

    diagnosis_rows = []
    keys: set[tuple[str, str]] = {("ICD9CM", "348.8")}
    any_codes: set[str] = set()
    code_hospitals = defaultdict(set)
    code_row_counts = Counter()
    unknown_terminology = Counter()

    for spec in DIAGNOSIS_FILES:
        records = load_records(spec["file_name"])
        for source_row, record in enumerate(records, start=2):
            terminology = text_or_blank(record[spec["terminology_field"]])
            code = text_or_blank(record[spec["code_field"]])
            vocabulary_id = TERMINOLOGY_TO_VOCABULARY.get(terminology, "")
            if terminology and not vocabulary_id:
                unknown_terminology[terminology] += 1
            if vocabulary_id and code:
                keys.add((vocabulary_id, code))
                code_hospitals[(vocabulary_id, code)].add(spec["hospital"])
                code_row_counts[(vocabulary_id, code)] += 1
            diagnosis_rows.append({
                "hospital": spec["hospital"],
                "source_row": source_row,
                "terminology": terminology,
                "vocabulary_id": vocabulary_id,
                "concept_code": code,
                "description": text_or_blank(record[spec["description_field"]]) if spec["description_field"] else "",
                "person_id": text_or_blank(record[spec["person_field"]]),
                "episode_id": text_or_blank(record[spec["episode_field"]]),
                "timestamp": text_or_blank(record[spec["timestamp_field"]]) if spec["timestamp_field"] else "",
            })

    drug_counts = Counter()
    for hospital, file_name, field, vocabulary_id in DRUG_FILES:
        for record in load_records(file_name):
            code = text_or_blank(record[field])
            if code:
                keys.add((vocabulary_id, code))
                drug_counts[(hospital, vocabulary_id, code)] += 1

    lab_code_counts = Counter()
    unit_counts = Counter()
    for hospital, file_name, code_field, unit_field, kind in LAB_FILES:
        for record in load_records(file_name):
            code = text_or_blank(record[code_field])
            unit = text_or_blank(record[unit_field])
            if code:
                lab_code_counts[(hospital, kind, code)] += 1
                if kind == "loinc":
                    keys.add(("LOINC", code))
                else:
                    any_codes.add(code)
            unit_counts[(hospital, unit)] += 1

    vital_counts = Counter()
    for hospital, file_name, field, vocabulary_id in VITAL_FILES:
        for record in load_records(file_name):
            code = text_or_blank(record[field])
            if not code:
                continue
            vital_counts[(hospital, code)] += 1
            if vocabulary_id:
                keys.add((vocabulary_id, code))
            else:
                any_codes.add(code)

    exact_names = {phrase for phrases in VITAL_SEARCH.values() for phrase in phrases}
    print(f"Distinct lookup keys: {len(keys)}; code strings searched in every vocabulary: {len(any_codes)}", flush=True)

    store = open_vocabulary_index(
        keys=keys,
        any_codes=any_codes,
        exact_names=exact_names,
        keep_vocabularies={"UCUM", *TYPE_VOCABULARIES},
        name_vocabularies={"LOINC", "SNOMED"},
    )
    if not store.concepts_by_code("ICD9CM", "348.8"):
        raise RuntimeError("Parser check failed: ICD9CM concept_code 348.8 was not indexed.")
    if store.vocabulary_row_counts["UCUM"] == 0:
        raise RuntimeError("UCUM has no rows in CONCEPT.csv.")
    if not store.concepts_by_code("UCUM", "mg"):
        sample = [code for (vocabulary_id, code) in store._by_vocab_code if vocabulary_id == "UCUM"][:15]
        print("WARNING: UCUM concept_code 'mg' was not found. Sample codes:", sample, flush=True)

    print("Classifying codes", flush=True)
    analyses = {}
    for vocabulary_id, concept_code in sorted(code_row_counts):
        analyses[(vocabulary_id, concept_code)] = analyze_code(store, vocabulary_id, concept_code, "Condition")

    diagnosis_code_csv = []
    diagnosis_target_csv = []
    for key in sorted(analyses):
        vocabulary_id, concept_code = key
        analysis = analyses[key]
        hospitals = "; ".join(sorted(code_hospitals[key]))
        diagnosis_code_csv.extend(code_rows_for(analysis, vocabulary_id, concept_code, hospitals, code_row_counts[key]))
        diagnosis_target_csv.extend(flatten_targets(analysis, vocabulary_id, concept_code))

    diagnosis_row_csv = []
    disposition_rows = Counter()
    disposition_by_hospital = Counter()
    flag_rows = Counter()
    flag_codes = Counter()
    domain_rows = Counter()
    for key, analysis in analyses.items():
        for flag in analysis["flags"]:
            flag_codes[flag] += 1
            flag_rows[flag] += code_row_counts[key]
    for row in diagnosis_rows:
        vocabulary_id = row["vocabulary_id"]
        code = row["concept_code"]
        if not code:
            disposition = "MISSING_CODE"
            domains = ""
            target_ids = ""
            unresolved = ""
            flags = "missing_code"
        elif not vocabulary_id:
            disposition = "UNKNOWN_TERMINOLOGY"
            domains = ""
            target_ids = ""
            unresolved = ""
            flags = "unknown_terminology"
        else:
            analysis = analyses[(vocabulary_id, code)]
            disposition = analysis["disposition"]
            domains = joined(analysis["domains"])
            target_ids = joined(concept.concept_id for concept in analysis["verified"])
            unresolved = joined(analysis["unresolved"])
            flags = joined(analysis["flags"])
            for domain in analysis["domains"]:
                domain_rows[(row["hospital"], domain)] += 1
        disposition_rows[disposition] += 1
        disposition_by_hospital[(row["hospital"], disposition)] += 1
        if not code or not vocabulary_id:
            plan = assignment_plan(None, disposition)
        else:
            plan = assignment_plan(analyses[(vocabulary_id, code)], disposition)
        diagnosis_row_csv.append({
            "hospital": row["hospital"],
            "source_row": row["source_row"],
            "terminology": row["terminology"],
            "vocabulary_id": vocabulary_id,
            "concept_code": code,
            "disposition": disposition,
            "target_domains": domains,
            "valid_standard_target_ids": target_ids,
            "unresolved_target_ids": unresolved,
            "flags": flags,
            "condition_route": plan["route"],
            "condition_occurrence_rows": plan["output_rows"],
            "possible_condition_rows": plan["possible_rows"],
            "condition_review": plan["review"],
            "condition_target_ids": plan["condition_target_ids"],
            "other_domain_target_ids": plan["other_target_ids"],
        })

    # Hospital 2 descriptions and possible duplicate pairs.
    other_names = defaultdict(set)
    h2_concept_ids = set()
    for row in diagnosis_rows:
        if row["hospital"] != "Hospital 2" or not row["vocabulary_id"] or not row["concept_code"]:
            continue
        analysis = analyses[(row["vocabulary_id"], row["concept_code"])]
        for concept in analysis["concepts"]:
            h2_concept_ids.add(concept.concept_id)
            other_names[normalize(concept.concept_name)].add((row["vocabulary_id"], row["concept_code"]))
            for synonym, _language in store.synonyms(concept.concept_id):
                other_names[normalize(synonym)].add((row["vocabulary_id"], row["concept_code"]))
    for key, analysis in analyses.items():
        for concept in analysis["concepts"]:
            other_names[normalize(concept.concept_name)].add(key)

    descriptions_by_code = defaultdict(set)
    description_rows = Counter()
    for row in diagnosis_rows:
        if row["hospital"] != "Hospital 2":
            continue
        descriptions_by_code[(row["vocabulary_id"], row["concept_code"])].add(row["description"])
        description_rows[(row["vocabulary_id"], row["concept_code"], row["description"])] += 1

    description_csv = []
    description_class_counts = Counter()
    description_class_rows = Counter()
    snomed_class_codes = Counter()
    for (vocabulary_id, concept_code, description), row_count in sorted(description_rows.items()):
        analysis = analyses.get((vocabulary_id, concept_code))
        if analysis is None or not analysis["concepts"]:
            label, reason = ("code_not_found", "")
            official = ""
        else:
            texts = []
            for concept in analysis["concepts"]:
                texts.append(concept.concept_name)
                texts.extend(synonym for synonym, _language in store.synonyms(concept.concept_id))
            official = joined(sorted({concept.concept_name for concept in analysis["concepts"]}))
            label, reason = classify_description(description, texts, other_names, (vocabulary_id, concept_code))
        description_class_counts[label] += 1
        description_class_rows[label] += row_count
        if vocabulary_id == "SNOMED":
            snomed_class_codes[(concept_code, label)] += 1
        description_csv.append({
            "vocabulary_id": vocabulary_id,
            "concept_code": concept_code,
            "official_names": official,
            "description": description,
            "description_class": label,
            "reason": reason,
            "row_count": row_count,
            "distinct_descriptions_for_code": len(descriptions_by_code[(vocabulary_id, concept_code)]),
        })

    duplicate_groups = defaultdict(list)
    for row in diagnosis_rows:
        if row["hospital"] != "Hospital 2":
            continue
        key = (row["person_id"], row["episode_id"], row["terminology"], row["concept_code"], row["timestamp"])
        duplicate_groups[key].append(row)
    duplicate_csv = []
    duplicate_group_count = 0
    for group_index, (key, rows) in enumerate(sorted(duplicate_groups.items()), start=1):
        descriptions = {item["description"] for item in rows}
        if len(rows) < 2 or len(descriptions) < 2:
            continue
        duplicate_group_count += 1
        for item in rows:
            duplicate_csv.append({
                "group_id": group_index,
                "person_id": key[0],
                "episode_id": key[1],
                "terminology": key[2],
                "concept_code": key[3],
                "timestamp": key[4],
                "source_row": item["source_row"],
                "description": item["description"],
            })

    # Drugs.
    drug_keys = sorted({(vocabulary_id, code) for _hospital, vocabulary_id, code in drug_counts})
    drug_analyses = {key: analyze_code(store, key[0], key[1], "Drug") for key in drug_keys}
    drug_code_csv = []
    drug_target_csv = []
    for vocabulary_id, concept_code in drug_keys:
        hospitals = sorted({hospital for hospital, vocab, code in drug_counts if vocab == vocabulary_id and code == concept_code})
        row_count = sum(drug_counts[(hospital, vocabulary_id, concept_code)] for hospital in hospitals)
        analysis = drug_analyses[(vocabulary_id, concept_code)]
        drug_code_csv.extend(code_rows_for(analysis, vocabulary_id, concept_code, "; ".join(hospitals), row_count))
        drug_target_csv.extend(flatten_targets(analysis, vocabulary_id, concept_code))

    # Labs.
    loinc_keys = sorted({code for (_hospital, kind, code) in lab_code_counts if kind == "loinc"})
    loinc_analyses = {code: analyze_code(store, "LOINC", code, "Measurement") for code in loinc_keys}
    loinc_csv = []
    for code in loinc_keys:
        row_count = lab_code_counts[("Hospital 2", "loinc", code)]
        loinc_csv.extend(code_rows_for(loinc_analyses[code], "LOINC", code, "Hospital 2", row_count))

    ucum_case = defaultdict(list)
    for (vocabulary_id, concept_code), concepts in store._by_vocab_code.items():
        if vocabulary_id == "UCUM":
            ucum_case[concept_code.casefold()].extend(concepts)
    unit_csv = []
    for (hospital, unit), row_count in sorted(unit_counts.items()):
        if not unit:
            unit_csv.append({
                "hospital": hospital, "unit_text": "", "row_count": row_count, "ucum_match": "missing",
                "concept_id": "", "concept_name": "", "standard_concept": "", "case_variant": "",
            })
            continue
        exact = [concept for concept in store.concepts_by_code("UCUM", unit) if concept.is_current()]
        variants = [concept.concept_code for concept in ucum_case.get(unit.casefold(), []) if concept.concept_code != unit]
        if exact:
            match = "exact"
            concept = exact[0]
            concept_id, concept_name, standard = concept.concept_id, concept.concept_name, concept.standard_concept
        elif variants:
            match = "case_differs_not_used"
            concept_id, concept_name, standard = "", "", ""
        else:
            match = "not_found"
            concept_id, concept_name, standard = "", "", ""
        unit_csv.append({
            "hospital": hospital,
            "unit_text": unit,
            "row_count": row_count,
            "ucum_match": match,
            "concept_id": concept_id,
            "concept_name": concept_name,
            "standard_concept": standard,
            "case_variant": joined(sorted(set(variants))),
        })

    local_csv = []
    for (hospital, kind, code), row_count in sorted(lab_code_counts.items()):
        if kind != "local":
            continue
        hits = store.concepts_by_code_any_vocabulary(code)
        if not hits:
            local_csv.append({
                "hospital": hospital, "local_code": code, "row_count": row_count, "hit_count": 0,
                "vocabulary_id": "", "concept_id": "", "concept_name": "", "domain_id": "", "standard_concept": "",
            })
            continue
        for concept in hits:
            local_csv.append({
                "hospital": hospital,
                "local_code": code,
                "row_count": row_count,
                "hit_count": len(hits),
                "vocabulary_id": concept.vocabulary_id,
                "concept_id": concept.concept_id,
                "concept_name": concept.concept_name,
                "domain_id": concept.domain_id,
                "standard_concept": concept.standard_concept,
            })

    h1_digit_ids = {
        int(code)
        for (hospital, code) in vital_counts
        if hospital == "Hospital 1" and code.isdigit()
    }
    if h1_digit_ids:
        print(f"Checking {len(h1_digit_ids)} Hospital 1 values as concept_id", flush=True)
        store.index_concept_ids(h1_digit_ids)
        found_digit_ids = {concept_id for concept_id in h1_digit_ids if store.concept(concept_id) is not None}
        if found_digit_ids:
            print(f"Indexing relationships for {len(found_digit_ids)} concept_id matches", flush=True)
            store.index_relationships(found_digit_ids)

    vital_csv = []
    vital_analyses = {}
    empty_digit = {
        "concept_id_match": "no",
        "concept_id_match_vocabulary": "",
        "concept_id_match_code": "",
        "concept_id_match_name": "",
        "concept_id_match_domain": "",
        "concept_id_match_invalid_reason": "",
        "concept_id_match_targets": "",
        "approved_map": "no",
    }
    for (hospital, code), row_count in sorted(vital_counts.items()):
        vocabulary_id = {"Hospital 1": "Nebraska Lexicon", "Hospital 3": "SNOMED"}.get(hospital, "")
        digit_fields = dict(empty_digit)
        if hospital == "Hospital 1" and code.isdigit() and store.concept(int(code)) is not None:
            matched = store.concept(int(code))
            verified, _unresolved, _value_count, _rows = collect_targets(store, [matched])
            digit_fields = {
                "concept_id_match": "yes",
                "concept_id_match_vocabulary": matched.vocabulary_id,
                "concept_id_match_code": matched.concept_code,
                "concept_id_match_name": matched.concept_name,
                "concept_id_match_domain": matched.domain_id,
                "concept_id_match_invalid_reason": matched.invalid_reason,
                "concept_id_match_targets": joined(
                    f"{concept.concept_id} {concept.concept_name} [{concept.domain_id}]" for concept in verified
                ),
                "approved_map": "no",
            }
        if not vocabulary_id:
            hits = store.concepts_by_code_any_vocabulary(code)
            vital_csv.append({
                "hospital": hospital,
                "source_value": code,
                "row_count": row_count,
                "lookup": "concept_code in any vocabulary",
                "hit_count": len(hits),
                "vocabulary_id": joined(sorted({concept.vocabulary_id for concept in hits})),
                "concept_id": joined(concept.concept_id for concept in hits),
                "concept_name": joined(concept.concept_name for concept in hits),
                "domain_id": joined(sorted({concept.domain_id for concept in hits})),
                "invalid_reason": joined(sorted({concept.invalid_reason for concept in hits})),
                "disposition": "",
                "target_concept_ids": "",
                "target_names": "",
                "target_domains": "",
                **digit_fields,
            })
            continue
        analysis = analyze_code(store, vocabulary_id, code, "Measurement")
        vital_analyses[(hospital, code)] = analysis
        concept = analysis["concepts"][0] if analysis["concepts"] else None
        vital_csv.append({
            "hospital": hospital,
            "source_value": code,
            "row_count": row_count,
            "lookup": vocabulary_id + " concept_code",
            "hit_count": len(analysis["concepts"]),
            "vocabulary_id": vocabulary_id if concept else "",
            "concept_id": joined(item.concept_id for item in analysis["concepts"]),
            "concept_name": joined(item.concept_name for item in analysis["concepts"]),
            "domain_id": joined(sorted({item.domain_id for item in analysis["concepts"]})),
            "invalid_reason": joined(sorted({item.invalid_reason for item in analysis["concepts"]})),
            "disposition": analysis["disposition"],
            "target_concept_ids": joined(item.concept_id for item in analysis["verified"]),
            "target_names": joined(item.concept_name for item in analysis["verified"]),
            "target_domains": joined(analysis["domains"]),
            **digit_fields,
        })

    search_csv = []
    phrases_by_name = {}
    for source_name, phrases in VITAL_SEARCH.items():
        for phrase in phrases:
            phrases_by_name[normalize(phrase)] = (source_name, phrase)
    reported_search = set()
    for phrase_key, (source_name, phrase) in phrases_by_name.items():
        concepts = []
        for concept in store.name_hits.get(phrase_key, []):
            concepts.append(concept)
        for concept_id, _synonym in store.synonym_name_hits.get(phrase_key, []):
            concept = store.concept(concept_id)
            if concept is not None:
                concepts.append(concept)
        unique = {}
        for concept in concepts:
            if concept.vocabulary_id in {"LOINC", "SNOMED"} and concept.is_standard():
                unique[concept.concept_id] = concept
        if not unique:
            search_csv.append({
                "local_name": source_name,
                "search_text": phrase,
                "approved_map": "no",
                "concept_id": "",
                "vocabulary_id": "",
                "concept_code": "",
                "concept_name": "",
                "domain_id": "",
            })
        for concept in sorted(unique.values(), key=lambda item: item.concept_id):
            reported_search.add((source_name, concept.concept_id))
            search_csv.append({
                "local_name": source_name,
                "search_text": phrase,
                "approved_map": "no",
                "concept_id": concept.concept_id,
                "vocabulary_id": concept.vocabulary_id,
                "concept_code": concept.concept_code,
                "concept_name": concept.concept_name,
                "domain_id": concept.domain_id,
            })

    write_csv(EXPLORATION_DIR / "diagnosis_codes.csv", CODE_HEADER, diagnosis_code_csv)
    write_csv(EXPLORATION_DIR / "diagnosis_targets.csv", TARGET_HEADER, diagnosis_target_csv)
    write_csv(EXPLORATION_DIR / "diagnosis_rows.csv", [
        "hospital", "source_row", "terminology", "vocabulary_id", "concept_code", "disposition",
        "target_domains", "valid_standard_target_ids", "unresolved_target_ids", "flags",
        "condition_route", "condition_occurrence_rows", "possible_condition_rows",
        "condition_review", "condition_target_ids", "other_domain_target_ids",
    ], diagnosis_row_csv)

    gap_codes = [
        (key, analysis) for key, analysis in analyses.items()
        if "has_maps_to_value" in analysis["flags"] and analysis["disposition"] == "NO_VALID_STANDARD_TARGET"
    ]
    gap_rows = []
    gap_detail_rows = []
    gap_primary = Counter()
    for key, analysis in sorted(gap_codes):
        gap = maps_to_gap(store, analysis)
        gap_primary[gap["primary"]] += 1
        source_name = analysis["concepts"][0].concept_name if analysis["concepts"] else ""
        gap_rows.append({
            "vocabulary_id": key[0],
            "concept_code": key[1],
            "row_count": code_row_counts[key],
            "source_name": source_name,
            "primary_reason": gap["primary"],
            "reasons": "; ".join(gap["reasons"]),
            "maps_to_value_used_as_condition": "no",
        })
        for detail in gap["detail_rows"]:
            gap_detail_rows.append({
                "vocabulary_id": key[0],
                "concept_code": key[1],
                "primary_reason": gap["primary"],
                **detail,
            })
    write_csv(EXPLORATION_DIR / "maps_to_value_gap.csv", [
        "vocabulary_id", "concept_code", "row_count", "source_name", "primary_reason", "reasons",
        "maps_to_value_used_as_condition",
    ], gap_rows)
    detail_header = [
        "vocabulary_id", "concept_code", "primary_reason", "source_concept_id", "source_is_current",
        "source_domain_id", "relationship_id", "relationship_invalid_reason", "relationship_valid_start_date",
        "relationship_valid_end_date", "relationship_is_current", "target_concept_id", "target_found",
        "target_name", "target_domain_id", "target_vocabulary_id", "target_standard_concept",
        "target_invalid_reason", "target_is_current",
    ]
    write_csv(EXPLORATION_DIR / "maps_to_value_relationships.csv", detail_header, gap_detail_rows)

    type_rows = []
    for concept in store._by_id.values():
        if concept.vocabulary_id not in TYPE_VOCABULARIES:
            continue
        type_rows.append({
            "vocabulary_id": concept.vocabulary_id,
            "concept_id": concept.concept_id,
            "concept_name": concept.concept_name,
            "domain_id": concept.domain_id,
            "standard_concept": concept.standard_concept,
            "concept_code": concept.concept_code,
            "invalid_reason": concept.invalid_reason,
            "valid_start_date": concept.valid_start_date,
            "valid_end_date": concept.valid_end_date,
            "is_current": "yes" if concept.is_current() else "no",
            "is_standard": "yes" if concept.is_standard() else "no",
            "assigned": "no",
        })
    type_rows.sort(key=lambda item: (item["vocabulary_id"], item["concept_id"]))
    write_csv(EXPLORATION_DIR / "type_concepts.csv", [
        "vocabulary_id", "concept_id", "concept_name", "domain_id", "standard_concept", "concept_code",
        "invalid_reason", "valid_start_date", "valid_end_date", "is_current", "is_standard", "assigned",
    ], type_rows)
    currency = relationship_accounting(store)
    write_csv(EXPLORATION_DIR / "h2_description_comparison.csv", [
        "vocabulary_id", "concept_code", "official_names", "description", "description_class",
        "reason", "row_count", "distinct_descriptions_for_code",
    ], description_csv)
    write_csv(EXPLORATION_DIR / "h2_possible_duplicate_pairs.csv", [
        "group_id", "person_id", "episode_id", "terminology", "concept_code", "timestamp", "source_row", "description",
    ], duplicate_csv)
    write_csv(EXPLORATION_DIR / "drug_codes.csv", CODE_HEADER, drug_code_csv)
    write_csv(EXPLORATION_DIR / "drug_targets.csv", TARGET_HEADER, drug_target_csv)
    write_csv(EXPLORATION_DIR / "lab_loinc_codes.csv", CODE_HEADER, loinc_csv)
    write_csv(EXPLORATION_DIR / "lab_units.csv", [
        "hospital", "unit_text", "row_count", "ucum_match", "concept_id", "concept_name", "standard_concept", "case_variant",
    ], unit_csv)
    write_csv(EXPLORATION_DIR / "lab_local_code_hits.csv", [
        "hospital", "local_code", "row_count", "hit_count", "vocabulary_id", "concept_id", "concept_name", "domain_id", "standard_concept",
    ], local_csv)
    write_csv(EXPLORATION_DIR / "vital_sign_lookup.csv", [
        "hospital", "source_value", "row_count", "lookup", "hit_count", "vocabulary_id", "concept_id", "concept_name",
        "domain_id", "invalid_reason", "disposition", "target_concept_ids", "target_names", "target_domains",
        "concept_id_match", "concept_id_match_vocabulary", "concept_id_match_code", "concept_id_match_name",
        "concept_id_match_domain", "concept_id_match_invalid_reason", "concept_id_match_targets", "approved_map",
    ], vital_csv)
    write_csv(EXPLORATION_DIR / "h2_vital_name_search.csv", [
        "local_name", "search_text", "approved_map", "concept_id", "vocabulary_id", "concept_code", "concept_name", "domain_id",
    ], search_csv)

    write_provenance(store, zip_path, digest)
    write_assessment(
        store=store,
        diagnosis_rows=diagnosis_rows,
        analyses=analyses,
        code_row_counts=code_row_counts,
        disposition_rows=disposition_rows,
        disposition_by_hospital=disposition_by_hospital,
        flag_codes=flag_codes,
        flag_rows=flag_rows,
        domain_rows=domain_rows,
        description_csv=description_csv,
        description_class_counts=description_class_counts,
        description_class_rows=description_class_rows,
        descriptions_by_code=descriptions_by_code,
        duplicate_group_count=duplicate_group_count,
        duplicate_csv=duplicate_csv,
        drug_counts=drug_counts,
        drug_analyses=drug_analyses,
        loinc_analyses=loinc_analyses,
        lab_code_counts=lab_code_counts,
        unit_csv=unit_csv,
        local_csv=local_csv,
        vital_counts=vital_counts,
        vital_analyses=vital_analyses,
        vital_csv=vital_csv,
        search_csv=search_csv,
        unknown_terminology=unknown_terminology,
        diagnosis_row_csv=diagnosis_row_csv,
        gap_rows=gap_rows,
        gap_detail_rows=gap_detail_rows,
        gap_primary=gap_primary,
        type_rows=type_rows,
        currency=currency,
    )
    write_condition_sttm()
    print("Assessment files written", flush=True)
    print(f"Diagnosis rows {len(diagnosis_rows)} dispositions {dict(disposition_rows)}", flush=True)
    print(f"Unknown terminology {dict(unknown_terminology)}", flush=True)
    print(f"H2 duplicate groups {duplicate_group_count}", flush=True)
    if sum(disposition_rows.values()) != len(diagnosis_rows):
        raise RuntimeError("Diagnosis disposition counts do not cover every source row.")
    return 0


def write_assessment(**kwargs) -> None:
    store = kwargs["store"]
    diagnosis_rows = kwargs["diagnosis_rows"]
    analyses = kwargs["analyses"]
    code_row_counts = kwargs["code_row_counts"]
    disposition_rows = kwargs["disposition_rows"]
    disposition_by_hospital = kwargs["disposition_by_hospital"]
    flag_codes = kwargs["flag_codes"]
    flag_rows = kwargs["flag_rows"]
    domain_rows = kwargs["domain_rows"]
    description_csv = kwargs["description_csv"]
    descriptions_by_code = kwargs["descriptions_by_code"]
    duplicate_group_count = kwargs["duplicate_group_count"]
    duplicate_csv = kwargs["duplicate_csv"]
    drug_counts = kwargs["drug_counts"]
    drug_analyses = kwargs["drug_analyses"]
    loinc_analyses = kwargs["loinc_analyses"]
    lab_code_counts = kwargs["lab_code_counts"]
    unit_csv = kwargs["unit_csv"]
    local_csv = kwargs["local_csv"]
    vital_counts = kwargs["vital_counts"]
    vital_csv = kwargs["vital_csv"]
    search_csv = kwargs["search_csv"]
    unknown_terminology = kwargs["unknown_terminology"]

    total_rows = len(diagnosis_rows)
    total_codes = len(analyses)
    hospital_rows = Counter(row["hospital"] for row in diagnosis_rows)
    hospital_codes = Counter()
    for row in diagnosis_rows:
        hospital_codes[(row["hospital"], row["vocabulary_id"], row["concept_code"])] += 0
    distinct_by_hospital = Counter(key[0] for key in hospital_codes)

    lines = [
        "# Evaluación semántica con el paquete Athena",
        "",
        "Evaluación corregida. No se ha creado CONDITION_OCCURRENCE.csv ni MEASUREMENT, y no se ha implementado su ETL. La hoja CONDITION_OCCURRENCE del STTM se escribe en esta misma ejecución. El dominio opcional recomendado es DRUG_EXPOSURE; no se implementa.",
        "",
        "Un código con varios destinos Condition vigentes conserva todos. No se ha tomado el primero. En un código de dominio mixto se conservan los destinos Condition y el resto queda en el registro auxiliar. Un destino que no es Condition no se fuerza a CONDITION_OCCURRENCE. `Maps to value` no se usa como condition_concept_id.",
        "",
        "La regla de cada concepto es: si tiene relaciones `Maps to` vigentes, los destinos estándar vigentes de esas relaciones son los candidatos. Si no tiene ninguna `Maps to` vigente y el concepto fuente es estándar vigente, el candidato es el propio concepto. `Maps to value` se registra aparte y no se usa como concepto de condición. Si el concepto vigente no aporta destino y un concepto histórico del mismo código sí tiene un `Maps to` vigente hacia un estándar actual, se conserva ese mapa histórico.",
        "",
        f"Filas de diagnóstico leídas: {total_rows}. Códigos distintos con vocabulario reconocido: {total_codes}.",
        "",
        "## Cobertura por hospital",
        "",
    ]
    hospital_table = []
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        rows = hospital_rows[hospital]
        codes = distinct_by_hospital[hospital]
        single = disposition_by_hospital[(hospital, "SINGLE_CONDITION_TARGET")]
        hospital_table.append([hospital, rows, codes, single, percent(single, rows)])
    lines.extend(markdown_table(
        ["Hospital", "Filas", "Códigos distintos", "Filas con un solo destino Condition", "% filas"],
        hospital_table,
    ))
    lines.extend(["", "## Disposición de las filas", ""])
    order = [
        "SINGLE_CONDITION_TARGET",
        "MULTIPLE_CONDITION_TARGETS",
        "NON_FOCUS_ONLY",
        "MIXED_DOMAIN",
        "NO_VALID_STANDARD_TARGET",
        "UNRESOLVED_TARGET",
        "NOT_FOUND",
        "MISSING_CODE",
        "UNKNOWN_TERMINOLOGY",
    ]
    lines.extend(markdown_table(
        ["Disposición", "Filas", "% filas", "Códigos"],
        [
            [name, disposition_rows[name], percent(disposition_rows[name], total_rows), sum(
                1 for analysis in analyses.values() if analysis["disposition"] == name
            )]
            for name in order if disposition_rows[name] or any(analysis["disposition"] == name for analysis in analyses.values())
        ],
    ))
    lines.extend([
        "",
        "`NON_FOCUS_ONLY` significa que todos los destinos estándar vigentes están fuera de Condition y la fila no entra en CONDITION_OCCURRENCE. `MIXED_DOMAIN` significa que hay al menos un destino Condition y otro de otro dominio: los destinos Condition sí entran y los demás se documentan aparte. `Maps to value` no se usa como concepto de condición.",
        "",
    ])
    value_only = [
        (key, analysis) for key, analysis in analyses.items()
        if "has_maps_to_value" in analysis["flags"] and analysis["disposition"] == "NO_VALID_STANDARD_TARGET"
    ]
    lines.append(f"Códigos sin destino `Maps to` estándar y con al menos un `Maps to value` vigente: {len(value_only)}.")
    if value_only:
        preview_values = sorted(value_only, key=lambda item: -code_row_counts[item[0]])[:8]
        lines.extend(["", *markdown_table(
            ["Vocabulario", "Código", "Filas", "Nombre fuente"],
            [[key[0], key[1], code_row_counts[key], analysis["concepts"][0].concept_name[:80] if analysis["concepts"] else ""] for key, analysis in preview_values],
        )])
    lines.extend([
        "",
        "## Grupos solapados",
        "",
        "Un código puede estar en más de un grupo. Los recuentos de esta tabla no se suman.",
        "",
    ])
    flag_order = [
        "not_found",
        "standard_focus_domain",
        "nonstandard_with_focus_map",
        "other_domain",
        "multiple_valid_targets",
        "has_maps_to_value",
        "deprecated_or_invalid",
        "no_valid_mapping",
        "unresolved_target",
        "historical_map_used",
        "historical_only",
        "official_one_to_many",
        "source_concept_ambiguity",
    ]
    lines.extend(markdown_table(
        ["Grupo", "Códigos", "Filas"],
        [[name, flag_codes[name], flag_rows[name]] for name in flag_order if flag_codes[name] or flag_rows[name]],
    ))
    lines.extend(["", "## Filas por hospital y dominio de destino", "", "Una fila con varios dominios se cuenta en cada dominio.", ""])
    domain_table = [
        [hospital, domain, count]
        for (hospital, domain), count in sorted(domain_rows.items())
    ]
    lines.extend(markdown_table(["Hospital", "Dominio de destino", "Filas"], domain_table))

    not_found = [(key, code_row_counts[key]) for key, analysis in analyses.items() if analysis["disposition"] == "NOT_FOUND"]
    lines.extend(["", f"## Códigos no encontrados ({len(not_found)} códigos)", ""])
    if not_found:
        lines.extend(markdown_table(
            ["Vocabulario", "Código", "Filas"],
            [[key[0], key[1], count] for key, count in sorted(not_found, key=lambda item: -item[1])[:40]],
        ))
        if len(not_found) > 40:
            lines.append("")
            lines.append("La tabla completa está en `data/exploration/diagnosis_codes.csv`.")
    else:
        lines.append("Ningún código de diagnóstico con terminología reconocida ha quedado sin concepto fuente.")

    multi = [(key, analysis) for key, analysis in analyses.items() if analysis["disposition"] == "MULTIPLE_CONDITION_TARGETS"]
    lines.extend(["", f"## Códigos con varios destinos Condition ({len(multi)} códigos)", ""])
    preview = sorted(multi, key=lambda item: -code_row_counts[item[0]])[:15]
    if preview:
        lines.extend(markdown_table(
            ["Vocabulario", "Código", "Filas", "Destinos"],
            [[key[0], key[1], code_row_counts[key], "; ".join(f"{concept.concept_id} {concept.concept_name}" for concept in analysis["verified"][:6])] for key, analysis in preview],
        ))
    else:
        lines.append("No hay códigos cuyo conjunto de destinos estándar vigentes sea solo Condition y tenga más de un destino.")

    lines.extend([
        "",
        "## Descripciones del Hospital 2",
        "",
        "La comparación usa el nombre oficial y los sinónimos Athena del código, en cualquier idioma presente en `CONCEPT_SYNONYM`. Una descripción distinta no se marca como contradicción por el cambio de idioma, una abreviatura o un sinónimo.",
        "",
        "Compatible: el texto normalizado coincide con el nombre o un sinónimo, está contenido de forma estrecha, o todos sus tokens de contenido están en el nombre oficial o en un sinónimo. Similitud léxica: el texto es casi el mismo que el nombre oficial, aunque coincida exactamente con el nombre de otro concepto; eso no se trata como contradicción. Posible desajuste semántico: el texto coincide exactamente con otro concepto indexado y no se parece al nombre de este código. Incierto: el texto difiere y no hay evidencia suficiente. Una descripción vacía se cuenta como ausente. Ninguna clase verifica clínicamente la fila y ninguna cambia el código fuente.",
        "",
        f"Grupos del Hospital 2 con el mismo paciente, episodio, terminología, código y fecha, y con descripciones distintas: {duplicate_group_count}. Filas en esos grupos: {len(duplicate_csv)}. Se conservan todas.",
        "",
        f"Códigos del Hospital 2 con más de una descripción, contando el texto vacío como un valor: {sum(1 for values in descriptions_by_code.values() if len(values) > 1)}.",
        "",
    ])
    class_order = ["compatible", "lexical_similarity", "missing", "possible_semantic_mismatch", "uncertain", "code_not_found"]
    lines.extend(markdown_table(
        ["Clase", "Descripciones distintas", "Filas"],
        [[label, kwargs["description_class_counts"][label], kwargs["description_class_rows"][label]] for label in class_order if kwargs["description_class_counts"][label]],
    ))
    mismatches = [row for row in description_csv if row["description_class"] == "possible_semantic_mismatch"]
    lines.extend(["", f"Descripciones con posible desajuste semántico: {len(mismatches)}. No se confirman como contradicción clínica. Muestra de hasta 15, ordenadas por filas:", ""])
    if mismatches:
        shown = sorted(mismatches, key=lambda item: -item["row_count"])[:15]
        lines.extend(markdown_table(
            ["Vocabulario", "Código", "Nombre oficial", "Descripción fuente", "Filas", "Motivo"],
            [[row["vocabulary_id"], row["concept_code"], row["official_names"][:80], row["description"][:80], row["row_count"], row["reason"][:120]] for row in shown],
        ))
    else:
        lines.append("Ninguna descripción coincide exactamente con otro concepto indexado sin parecerse al nombre de su código.")
    lines.extend([
        "",
        "Los códigos SNOMED 21107000 y 127348004 se inspeccionan como ejemplos de inconsistencia probable en la fuente. El mapeo reproducible sigue siendo el concepto oficial del código. No se cambia el código a partir de la descripción y no se presenta la comparación como validación clínica.",
        "",
    ])
    for vocabulary_id, concept_code in INSPECTED_DESCRIPTION_CODES:
        example = [row for row in description_csv if row["concept_code"] == concept_code and row["vocabulary_id"] == vocabulary_id]
        if not example:
            lines.append(f"SNOMED {concept_code} no tiene descripciones en el Hospital 2.")
            continue
        lines.append(f"SNOMED {concept_code}. Nombre oficial: {example[0]['official_names']}.")
        lines.append("")
        lines.extend(markdown_table(
            ["Descripción fuente", "Filas", "Clase"],
            [[row["description"], row["row_count"], row["description_class"]] for row in example],
        ))
        lines.append("")

    h1_rows = [row for row in vital_csv if row["hospital"] == "Hospital 1"]
    h1_code_hits = sum(1 for row in h1_rows if str(row["hit_count"]) not in ("", "0"))
    h1_id_hits = sum(1 for row in h1_rows if row.get("concept_id_match") == "yes")
    lines.extend([
        "",
        "## Signos vitales",
        "",
        (
            "No se asigna ninguna unidad a partir del valor numérico. Los archivos de signos no traen columna de unidad. "
            "La búsqueda por `concept_code` es la consulta principal. "
            f"En el Hospital 1, {h1_code_hits} de {len(h1_rows)} valores existen como `concept_code` de Nebraska Lexicon. "
            f"{h1_id_hits} coinciden con un `concept_id` de Nebraska Lexicon. "
            "Esa coincidencia se documenta aparte y no se aprueba como mapeo: el campo se ha leído como código, no como identificador OMOP."
        ),
        "",
    ])
    lines.extend(markdown_table(
        ["Hospital", "Valor fuente", "Filas", "Hallazgos por código", "Dominio", "invalid_reason", "Disposición", "Dominios destino"],
        [[
            row["hospital"], row["source_value"], row["row_count"], row["hit_count"], row["domain_id"],
            row["invalid_reason"], row["disposition"], row["target_domains"],
        ] for row in vital_csv],
    ))
    digit_rows = [row for row in vital_csv if row.get("concept_id_match") == "yes"]
    lines.extend(["", "Coincidencias del valor del Hospital 1 con `concept_id`, sin aprobar el mapeo:", ""])
    if digit_rows:
        lines.extend(markdown_table(
            ["Valor", "Filas", "concept_id", "concept_code", "Nombre", "Dominio", "invalid_reason", "Destinos estándar vigentes"],
            [[
                row["source_value"], row["row_count"], row["source_value"], row["concept_id_match_code"],
                row["concept_id_match_name"], row["concept_id_match_domain"], row["concept_id_match_invalid_reason"],
                row["concept_id_match_targets"],
            ] for row in digit_rows],
        ))
    else:
        lines.append("Ningún valor del Hospital 1 coincide con un concept_id del paquete.")
    missing_digits = [
        row["source_value"] for row in vital_csv
        if row["hospital"] == "Hospital 1" and row.get("concept_id_match") != "yes"
    ]
    if missing_digits:
        lines.append("")
        lines.append("Valores del Hospital 1 que no coinciden ni con un concept_code ni con un concept_id: " + ", ".join(missing_digits) + ".")
    lines.extend([
        "",
        "Para los siete nombres locales del Hospital 2 se ha buscado el texto exacto, ya normalizado en minúsculas, como nombre o sinónimo de un concepto estándar vigente de LOINC o SNOMED. El resultado es una búsqueda, no un mapeo aprobado.",
        "",
    ])
    search_hits = [row for row in search_csv if row["concept_id"]]
    if search_hits:
        lines.extend(markdown_table(
            ["Nombre local", "Texto buscado", "vocabulary_id", "concept_id", "Código", "Nombre", "Dominio"],
            [[row["local_name"], row["search_text"], row["vocabulary_id"], row["concept_id"], row["concept_code"], row["concept_name"], row["domain_id"]] for row in search_hits[:40]],
        ))
    else:
        lines.append("Ningún texto buscado ha coincidido de forma exacta con un concepto estándar vigente de LOINC o SNOMED.")
    missed = sorted({row["local_name"] + " / " + row["search_text"] for row in search_csv if not row["concept_id"]})
    if missed:
        lines.extend(["", "Búsquedas exactas sin coincidencia: " + "; ".join(missed) + "."])

    lines.extend(["", "## Medicamentos", ""])
    drug_summary = []
    for hospital, _file_name, _field, vocabulary_id in DRUG_FILES:
        codes = [code for (hosp, vocab, code) in drug_counts if hosp == hospital and vocab == vocabulary_id]
        rows = sum(drug_counts[(hospital, vocabulary_id, code)] for code in codes)
        found = 0
        with_drug = 0
        multiple = 0
        unresolved = 0
        for code in codes:
            analysis = drug_analyses[(vocabulary_id, code)]
            if analysis["concepts"]:
                found += 1
            drug_targets = [concept for concept in analysis["verified"] if concept.domain_id == "Drug"]
            if drug_targets:
                with_drug += 1
            if len(analysis["verified"]) > 1:
                multiple += 1
            if analysis["unresolved"]:
                unresolved += 1
        drug_summary.append([hospital, vocabulary_id, len(codes), rows, found, with_drug, multiple, unresolved])
    lines.extend(markdown_table(
        ["Hospital", "Vocabulario", "Códigos", "Filas", "Códigos encontrados", "Con destino Drug", "Con más de un destino", "Con destino ausente del paquete"],
        drug_summary,
    ))
    atc_keys = [key for key in drug_analyses if key[0] == "ATC"]
    atc_found = sum(1 for key in atc_keys if drug_analyses[key]["concepts"])
    atc_with_drug = 0
    atc_multiple = 0
    atc_unresolved = 0
    atc_without_target = 0
    atc_rxnorm = 0
    atc_extension = 0
    atc_classification = 0
    for key in atc_keys:
        analysis = drug_analyses[key]
        drug_targets = [concept for concept in analysis["verified"] if concept.domain_id == "Drug"]
        if drug_targets:
            atc_with_drug += 1
        if len(analysis["verified"]) > 1:
            atc_multiple += 1
        if analysis["unresolved"]:
            atc_unresolved += 1
        if not analysis["verified"]:
            atc_without_target += 1
        target_vocabularies = {concept.vocabulary_id for concept in drug_targets}
        if "RxNorm" in target_vocabularies:
            atc_rxnorm += 1
        if "RxNorm Extension" in target_vocabularies:
            atc_extension += 1
        if any(concept.standard_concept == "C" and concept.domain_id == "Drug" for concept in analysis["concepts"]):
            atc_classification += 1
    rxnorm_present = store.vocabulary_row_counts.get("RxNorm", 0) > 0
    if rxnorm_present:
        drug_note = (
            f"RxNorm está en el paquete. De {len(atc_keys)} códigos ATC distintos, {atc_found} se han encontrado. "
            f"{atc_classification} tienen un concepto fuente de dominio Drug con `standard_concept` C, así que el código ATC no se usa como concepto estándar de la fila. "
            f"{atc_with_drug} tienen al menos un destino estándar vigente en dominio Drug: {atc_rxnorm} incluyen algún destino RxNorm y {atc_extension} algún destino RxNorm Extension. "
            f"{atc_multiple} tienen más de un destino estándar vigente; no se elige uno. "
            f"{atc_without_target} no tienen destino estándar vigente verificable. "
            f"{atc_unresolved} tienen algún concept_id de destino que no está en `CONCEPT.csv`. No se ha inventado ningún concepto."
        )
    else:
        drug_note = (
            "RxNorm no está en el paquete descargado. Los conceptos ATC encontrados están en dominio Drug con `standard_concept` C, es decir, son clasificación y no un concepto estándar de fila. "
            "En este paquete casi no hay filas `Maps to` para esos códigos. No se interpreta esa ausencia como prueba de que ATC no tenga mapa oficial: el destino habitual es RxNorm y ese vocabulario no se descargó. "
            "Un concept_id de destino que no está en `CONCEPT.csv` se conserva sin nombre y sin dominio. No se ha inventado ningún concepto RxNorm."
        )
    lines.extend([
        "",
        drug_note,
        "",
        "## Laboratorio",
        "",
    ])
    loinc_codes = list(loinc_analyses)
    loinc_rows = sum(lab_code_counts[("Hospital 2", "loinc", code)] for code in loinc_codes)
    loinc_found = sum(1 for analysis in loinc_analyses.values() if analysis["concepts"])
    loinc_standard = sum(1 for analysis in loinc_analyses.values() if analysis["disposition"] == "SINGLE_MEASUREMENT_TARGET")
    lines.append(f"Códigos LOINC distintos del Hospital 2: {len(loinc_codes)}. Filas: {loinc_rows}. Encontrados en LOINC: {loinc_found}. Con un solo destino estándar Measurement, o siendo ya ese concepto: {loinc_standard}.")
    lines.append("")
    unit_status = Counter((row["hospital"], row["ucum_match"]) for row in unit_csv)
    unit_table = []
    for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
        for status in ("exact", "case_differs_not_used", "not_found", "missing"):
            matches = [row for row in unit_csv if row["hospital"] == hospital and row["ucum_match"] == status]
            unit_table.append([hospital, status, len(matches), sum(row["row_count"] for row in matches)])
    lines.extend(markdown_table(["Hospital", "Resultado UCUM", "Textos distintos", "Filas"], unit_table))
    lines.extend([
        "",
        "La coincidencia UCUM es exacta, respetando mayúsculas. Una variante que solo cambia las mayúsculas se anota y no se usa como mapa. No se ha traducido el texto de la unidad.",
        "",
        "Los códigos locales de laboratorio del Hospital 1 y del Hospital 3 se han buscado como `concept_code` en todos los vocabularios del paquete. Una coincidencia de cadena no es un mapeo.",
        "",
    ])
    local_codes = {(row["hospital"], row["local_code"]) for row in local_csv}
    local_with_hits = {(row["hospital"], row["local_code"]) for row in local_csv if row["hit_count"]}
    lines.append(f"Códigos locales distintos: {len(local_codes)}. Códigos cuya cadena aparece en algún vocabulario del paquete: {len(local_with_hits)}.")
    if unknown_terminology:
        lines.extend(["", f"Terminologías de diagnóstico no reconocidas: {dict(unknown_terminology)}."])
    lines.extend([
        "",
        "## Filas previstas de CONDITION_OCCURRENCE",
        "",
        "El recuento aplica la política de mapeo y no escribe la tabla clínica. Un destino Condition vigente cuenta como una fila de salida. Un código de varios destinos Condition conserva todos. Un código mixto conserva solo los destinos Condition. Un código cuyo dominio fuente vigente es Condition y no tiene destino estándar cuenta como una fila con condition_concept_id 0. Un código de otro dominio no entra. Un código no encontrado, un destino ausente del paquete o una ambigüedad entre conceptos fuente queda en revisión y no suma filas.",
        "",
    ])
    route_rows = Counter()
    route_output = Counter()
    route_possible = Counter()
    for row in kwargs["diagnosis_row_csv"]:
        route_rows[row["condition_route"]] += 1
        route_output[row["condition_route"]] += int(row["condition_occurrence_rows"])
        route_possible[row["condition_route"]] += int(row["possible_condition_rows"])
    expected_rows = sum(route_output.values())
    review_source_rows = sum(count for route, count in route_rows.items() if route.startswith("review_"))
    lines.append(f"Filas de origen: {total_rows}. Filas previstas de CONDITION_OCCURRENCE: {expected_rows}. Filas de origen dejadas en revisión: {review_source_rows}.")
    lines.append("")
    lines.extend(markdown_table(
        ["Ruta", "Filas de origen", "Filas CONDITION_OCCURRENCE", "Filas posibles si se aceptara la ambigüedad"],
        [
            [route, route_rows[route], route_output[route], route_possible[route]]
            for route in sorted(route_rows)
        ],
    ))
    lines.extend([
        "",
        "La ambigüedad de concepto fuente no se convierte en filas. El uno-a-muchos oficial, cuando sale de un solo concepto fuente, sí se conserva entero.",
        "",
        "## Maps to value sin Maps to estándar",
        "",
        f"Códigos con `Maps to value` vigente y sin destino estándar de `Maps to`: {len(kwargs['gap_rows'])}. `Maps to value` no se convierte en condition_concept_id.",
        "",
    ])
    if kwargs["gap_primary"]:
        lines.extend(markdown_table(
            ["Motivo principal", "Códigos"],
            [[reason, count] for reason, count in sorted(kwargs["gap_primary"].items())],
        ))
    currency = kwargs["currency"]
    lines.extend([
        "",
        "Relaciones `Maps to` almacenadas para los conceptos consultados: "
        f"{currency['maps_to_stored']}. Vigentes: {currency['maps_to_current']}. "
        f"Con `invalid_reason`: {currency['maps_to_invalid_reason']}. "
        f"Caducadas por `valid_end_date`: {currency['maps_to_expired']}. "
        f"Con `valid_start_date` posterior a la fecha de validez: {currency['maps_to_future_start']}. "
        f"Vigentes cuyo concepto de destino no está en CONCEPT.csv: {currency['current_maps_to_target_absent']}. "
        "Una relación vigente con destino ausente se cuenta como destino no resuelto y no como destino estándar.",
        "",
        "Detalle de los códigos pedidos. Cada fila es una relación del paquete, vigente o no.",
        "",
    ])
    for vocabulary_id, concept_code in INSPECTED_MAP_CODES:
        detail = [
            row for row in kwargs["gap_detail_rows"]
            if row["vocabulary_id"] == vocabulary_id and row["concept_code"] == concept_code
        ]
        summary = next((row for row in kwargs["gap_rows"] if row["vocabulary_id"] == vocabulary_id and row["concept_code"] == concept_code), None)
        if summary is None:
            lines.append(f"{vocabulary_id} {concept_code} no está en el grupo de `Maps to value` sin destino estándar.")
            lines.append("")
            continue
        lines.append(f"{vocabulary_id} {concept_code}: {summary['source_name']}. Motivo: {summary['primary_reason']}. Filas de origen: {summary['row_count']}.")
        lines.append("")
        lines.extend(markdown_table(
            ["Relación", "Vigente", "Destino", "Encontrado", "Nombre", "Dominio", "Estándar", "invalid_reason destino"],
            [[
                row["relationship_id"], row["relationship_is_current"], row["target_concept_id"],
                row["target_found"], row["target_name"][:70], row["target_domain_id"],
                row["target_standard_concept"], row["target_invalid_reason"],
            ] for row in detail],
        ))
        lines.append("")
    lines.extend([
        "## Conceptos de tipo",
        "",
        "Los archivos de origen no dicen si el dato procede de una historia clínica electrónica, de una reclamación o de un registro. `condition_type_concept_id` es obligatorio, así que se guarda 0. No se asigna EHR, claim ni registry. La tabla siguiente reúne conceptos de tipo cuyo nombre contiene una de esas procedencias. La lista completa está en `data/exploration/type_concepts.csv`.",
        "",
    ])
    hinted = [
        row for row in kwargs["type_rows"]
        if row["is_standard"] == "yes" and any(hint in row["concept_name"].casefold() for hint in PROVENANCE_NAME_HINTS)
    ]
    if hinted:
        lines.extend(markdown_table(
            ["Vocabulario", "concept_id", "Nombre", "Dominio", "Estándar", "Vigente"],
            [[row["vocabulary_id"], row["concept_id"], row["concept_name"], row["domain_id"], row["is_standard"], row["is_current"]] for row in hinted],
        ))
    else:
        lines.append("Ningún concepto estándar vigente de los vocabularios de tipo tiene en el nombre EHR, claim, registry, death certificate, dispensing o prescription.")
    type_counts = Counter(row["vocabulary_id"] for row in kwargs["type_rows"])
    standard_counts = Counter(row["vocabulary_id"] for row in kwargs["type_rows"] if row["is_standard"] == "yes")
    lines.extend([
        "",
        *markdown_table(
            ["Vocabulario", "Conceptos leídos", "Estándar vigente"],
            [[name, type_counts[name], standard_counts[name]] for name in TYPE_VOCABULARIES],
        ),
        "",
        "## Dominio opcional",
        "",
        "La recomendación es DRUG_EXPOSURE. No se implementa en esta ejecución. Los signos vitales se conservan como evidencia de la comparación y no se aprueban como mapeo.",
        "",
    ])
    vital_rows = sum(row["row_count"] for row in vital_csv)
    drug_rows = sum(drug_counts.values())

    def drug_hits(hospital, vocabulary_id):
        codes = [code for (hosp, vocab, code) in drug_counts if hosp == hospital and vocab == vocabulary_id]
        with_drug = 0
        for code in codes:
            analysis = drug_analyses[(vocabulary_id, code)]
            if any(concept.domain_id == "Drug" for concept in analysis["verified"]):
                with_drug += 1
        return len(codes), with_drug
    h1_n, h1_drug = drug_hits("Hospital 1", "ATC")
    h2_n, h2_drug = drug_hits("Hospital 2", "ATC")
    h3_n, h3_drug = drug_hits("Hospital 3", "SNOMED")
    h3_measurement = sum(
        1 for row in vital_csv
        if row["hospital"] == "Hospital 3" and "Measurement" in str(row["target_domains"])
    )
    lines.extend(markdown_table(
        ["Criterio", "Medicamentos", "Signos vitales"],
        [
            ["Filas de origen", drug_rows, vital_rows],
            ["Identificación por códigos oficiales", "ATC, SNOMED y RxNorm están en el paquete", "Parcial"],
            ["Hospital 1", f"{h1_drug}/{h1_n} códigos ATC con destino Drug", f"{h1_code_hits}/{len(h1_rows)} códigos Nebraska como concept_code"],
            ["Hospital 2", f"{h2_drug}/{h2_n} códigos ATC con destino Drug", "Nombres locales sin mapeo aprobado"],
            ["Hospital 3", f"{h3_drug}/{h3_n} códigos SNOMED con destino Drug", f"{h3_measurement} códigos con algún destino Measurement"],
            ["Información ausente", "Dosis, pauta y vía no se mapean", "No hay unidades en la fuente"],
        ],
    ))
    lines.extend([
        "",
        (
            f"De {len(atc_keys)} códigos ATC distintos, {atc_with_drug} tienen destino estándar Drug y {atc_multiple} tienen más de un destino. "
            "No se elige un destino. Las coincidencias de concept_id de Nebraska Lexicon no se aprueban como mapeo del Hospital 1."
            if rxnorm_present
            else "RxNorm no está en este paquete, así que la recomendación de medicamentos queda limitada por esa ausencia."
        ),
        "",
        "## Archivos",
        "",
        "- `documentation/vocabulary_provenance.md`",
        "- `documentation/semantic_assessment.md`",
        "- `documentation/STTM.xlsx` hoja CONDITION_OCCURRENCE",
        "- `data/exploration/diagnosis_codes.csv`",
        "- `data/exploration/diagnosis_targets.csv`",
        "- `data/exploration/diagnosis_rows.csv`",
        "- `data/exploration/maps_to_value_gap.csv`",
        "- `data/exploration/maps_to_value_relationships.csv`",
        "- `data/exploration/type_concepts.csv`",
        "- `data/exploration/h2_description_comparison.csv`",
        "- `data/exploration/h2_possible_duplicate_pairs.csv`",
        "- `data/exploration/drug_codes.csv`",
        "- `data/exploration/drug_targets.csv`",
        "- `data/exploration/lab_loinc_codes.csv`",
        "- `data/exploration/lab_units.csv`",
        "- `data/exploration/lab_local_code_hits.csv`",
        "- `data/exploration/vital_sign_lookup.csv`",
        "- `data/exploration/h2_vital_name_search.csv`",
        "",
    ])
    (DOCUMENTATION_DIR / "semantic_assessment.md").write_text("\n".join(lines), encoding="utf-8")


def write_condition_sttm() -> None:
    """Add the CONDITION_OCCURRENCE sheet. Existing sheets stay unchanged."""
    import openpyxl

    path = DOCUMENTATION_DIR / "STTM.xlsx"
    workbook = openpyxl.load_workbook(path)
    if "CONDITION_OCCURRENCE" in workbook.sheetnames:
        del workbook["CONDITION_OCCURRENCE"]
    sheet = workbook.create_sheet("CONDITION_OCCURRENCE")
    header = [
        "Source hospital", "Source table", "Source field", "OMOP table", "OMOP field",
        "Transformation", "Vocabulary / mapping", "Notes / assumptions",
    ]
    def _cell(value):
        return None if value == "" else value

    sheet.append(header)
    hospitals = [
        ("Hospital 1", "diagnosticos_hospital1.csv", "NHC", "idEpisodi", "Codificacion", "Codigo_diagnostico", "Descripcion_diagnostico", "FechaDiag", "HoraDiag", "Tipo_diagnostico", "NumDiag"),
        ("Hospital 2", "diagnosticos_hospital2.csv", "paciente_id", "episodio_id", "terminologia", "codigo", "text_diagnostico", "fecha_hora_diagnostico", "", "", ""),
        ("Hospital 3", "diagnosticos_hospital3.csv", "id_px", "id_epi", "catalogo", "codi_dx", "", "fecha_dx", "", "", "id_dx"),
    ]
    table = "CONDITION_OCCURRENCE"
    for hospital, source, person_field, episode_field, terminology_field, code_field, description_field, date_field, time_field, status_field, extra_field in hospitals:
        if time_field:
            datetime_rule = f"When {time_field} is present, combine it with {date_field}. If the time is missing, leave NULL."
        elif hospital == "Hospital 2":
            datetime_rule = f"When {date_field} includes a clock time, store that datetime. Do not invent 00:00:00."
        else:
            datetime_rule = "Leave NULL. No clock time is recorded."
        rows = [
            (person_field, "person_id", f"Use the PERSON person_id from {person_field}.", "", ""),
            ("", "condition_occurrence_id", "After included rows are ordered by hospital, source row, and target concept_id, assign consecutive integers starting at 1.", "", "One source row can produce more than one output row."),
            (code_field, "condition_concept_id", "Store every current standard Condition target. If the current source concept is in the Condition domain and has no standard target, store 0.", "Athena Maps to. Maps to value is not used.", "Non-Condition targets stay in the lineage file."),
            (date_field, "condition_start_date", f"Parse the calendar date in {date_field}.", "", "Rows dated after death are kept."),
            (f"{date_field}; {time_field}" if time_field else date_field, "condition_start_datetime", datetime_rule, "", ""),
            ("", "condition_end_date", "Leave NULL.", "", ""),
            ("", "condition_end_datetime", "Leave NULL.", "", ""),
            ("", "condition_type_concept_id", "Store 0. The diagnosis provenance is unknown.", "0 means no matching concept. EHR, claim, and registry are not assigned.", ""),
            ("", "condition_status_concept_id", "Leave NULL.", "", "P/S is not mapped to a status concept."),
            (status_field, "condition_status_source_value", f"Copy {status_field} verbatim." if status_field else "Leave NULL.", "", "P and S are kept as text." if status_field else ""),
            ("", "stop_reason", "Leave NULL.", "", ""),
            ("", "provider_id", "Leave NULL.", "", ""),
            (episode_field, "visit_occurrence_id", f"Use the VISIT_OCCURRENCE visit_occurrence_id from {episode_field}.", "", ""),
            ("", "visit_detail_id", "Leave NULL.", "", ""),
            (code_field, "condition_source_value", f"Store {code_field} as text, including leading zeros.", "", ""),
            (code_field, "condition_source_concept_id", "Store the Athena concept_id of the source concept used for the mapping. Store 0 when the code is not in the vocabulary.", "The original terminology selects ICD9CM, ICD10CM, or SNOMED.", "When several current source concepts share the same targets, store the lowest concept_id. Disagreeing candidates are not loaded."),
        ]
        for source_field, omop_field, transformation, vocabulary, notes in rows:
            sheet.append([_cell(value) for value in (hospital, source, source_field, table, omop_field, transformation, vocabulary, notes)])
        if description_field:
            sheet.append([_cell(value) for value in (hospital, source, description_field, table, "Not mapped", "Keep the original description in the diagnosis lineage file.", "", "A possible description mismatch is flagged and does not change the source code.")])
        if extra_field:
            sheet.append([_cell(value) for value in (hospital, source, extra_field, table, "Not mapped", f"Keep {extra_field} in the diagnosis lineage file.", "", "This source identifier is not condition_occurrence_id.")])
        sheet.append([_cell(value) for value in (hospital, source, terminology_field, table, "Not mapped", f"Keep {terminology_field} in the diagnosis lineage file.", "The original terminology selects ICD9CM, ICD10CM, or SNOMED for condition_source_concept_id.", "")])
        sheet.append([_cell(value) for value in (hospital, source, "source row", table, "Not mapped", "Keep the 1-based CSV row number in the diagnosis lineage file.", "", "Possible duplicate rows are kept.")])
    for column, width in zip("ABCDEFGH", (16, 32, 28, 24, 32, 88, 72, 72)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    workbook.save(path)


if __name__ == "__main__":
    sys.exit(main())
