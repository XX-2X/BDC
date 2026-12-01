"""Transform the three medication files into DRUG_EXPOSURE.

The ETL reads documentation/mappings/drug_product_mapping.csv and
drug_route_mapping.csv. It does not search concept names. A confirmed
combination keeps one row per official ingredient. Strength and form are
not invented to choose a more specific product.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from assess_semantics import analyze_code, select_source_concepts, sha256_file
from data_quality import _event_after_death, load_death_index
from death import parse_clock_time
from person import is_missing
from explore_drugs import DRUG_CLASSES, _open_store, read_drug_rows
from vocabulary import find_vocabulary_zip

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"
MAPPING_DIR = PROJECT_ROOT / "documentation" / "mappings"
STTM_PATH = PROJECT_ROOT / "documentation" / "STTM.xlsx"
PRODUCT_PATH = MAPPING_DIR / "drug_product_mapping.csv"
ROUTE_PATH = MAPPING_DIR / "drug_route_mapping.csv"

EVALUATION_DATE = "2026-11-29"
VOCABULARY_SHA256 = "c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248"
PENDING = "pending_chatgpt_review"
APPROVED = "approved"

PRODUCT_DECISIONS = {
    "equivalent_mapping",
    "confirmed_combination",
    "unmapped",
    "code_not_found",
    "ambiguous",
    "unresolved_target",
}
ROUTE_DECISIONS = {"equivalent_mapping", "broader_mapping", "unmapped", "code_not_found", "ambiguous"}

PRODUCT_COLUMNS = [
    "hospital",
    "source_vocabulary",
    "source_code",
    "original_descriptions",
    "source_concept_id",
    "source_concept_name",
    "source_concept_class",
    "source_candidate_concept_ids",
    "standard_target_concept_id",
    "standard_target_concept_name",
    "target_vocabulary",
    "target_concept_class",
    "unresolved_target_concept_ids",
    "mapping_relationship",
    "mapping_decision",
    "review_status",
    "mapping_evidence",
    "mapping_limitations",
    "athena_package_sha256",
    "evaluation_date",
]
ROUTE_COLUMNS = [
    "hospital",
    "source_vocabulary",
    "source_value",
    "source_concept_id",
    "source_concept_name",
    "standard_route_concept_id",
    "standard_route_concept_name",
    "target_vocabulary",
    "mapping_relationship",
    "mapping_decision",
    "review_status",
    "mapping_evidence",
    "mapping_limitations",
    "athena_package_sha256",
    "evaluation_date",
]
DRUG_COLUMNS = [
    "drug_exposure_id",
    "person_id",
    "drug_concept_id",
    "drug_exposure_start_date",
    "drug_exposure_start_datetime",
    "drug_exposure_end_date",
    "drug_exposure_end_datetime",
    "verbatim_end_date",
    "drug_type_concept_id",
    "stop_reason",
    "refills",
    "quantity",
    "days_supply",
    "sig",
    "route_concept_id",
    "lot_number",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "drug_source_value",
    "drug_source_concept_id",
    "route_source_value",
    "dose_unit_source_value",
]
NULL_FIELDS = (
    "stop_reason",
    "refills",
    "quantity",
    "days_supply",
    "lot_number",
    "provider_id",
    "visit_detail_id",
    "dose_unit_source_value",
)
ORIGINAL_FIELDS = [
    "NHC",
    "idEpisodi",
    "idPrec",
    "Descripcion_farmaco",
    "FrecUso",
    "IniDiaPres",
    "FinDiaPres",
    "IniHourPres",
    "FinHourPres",
    "idViaAdm",
    "Local_Drugname",
    "code_ATC",
    "DiaSumMin",
    "DiaSumMax",
    "dias_tratamiento",
    "paciente_id",
    "episodio_id",
    "prescripcion_id",
    "text_farmaco",
    "codigo_atc",
    "frecuencia_farmaco",
    "via_administracion",
    "fecha_hora_inicio",
    "fecha_hora_fin",
    "id_drugp",
    "id_px",
    "id_epi",
    "codi_snomed",
    "nom_drug",
    "frec_snomed",
    "route_snomed",
    "fecha_inicio",
    "fecha_fin",
]
LINEAGE_EXTRA = [
    "hospital",
    "source_file",
    "source_row",
    "prescription_id",
    "drug_exposure_id",
    "person_id",
    "episode_id",
    "source_vocabulary",
    "source_code",
    "description",
    "local_medication_code",
    "start_date",
    "start_time",
    "end_date",
    "end_time",
    "time_comparison",
    "route_text",
    "frequency_text",
    "treatment_duration",
    "sum_min",
    "sum_max",
    "source_concept_id",
    "source_candidate_concept_ids",
    "standard_target_concept_id",
    "official_target_concept_ids",
    "unresolved_target_concept_ids",
    "mapping_relationship",
    "mapping_decision",
    "mapping_evidence",
    "mapping_limitations",
    "mapping_method",
    "review_status",
    "possible_duplicate",
    "frequency_source_concept_id",
    "frequency_source_concept_name",
    "frequency_standard_concept_id",
    "frequency_standard_concept_name",
    "route_concept_id",
]
LINEAGE_COLUMNS = ORIGINAL_FIELDS + LINEAGE_EXTRA
HOSPITAL_RANK = {"Hospital 1": 0, "Hospital 2": 1, "Hospital 3": 2}

# Reviewed ATC combinations. The names are the official ingredient targets.
# No dose-free combined standard concept was found for these names.
CONFIRMED_COMBINATIONS = {
    "A10BD07": frozenset({"sitagliptin", "metformin"}),
    "A10BD08": frozenset({"vildagliptin", "metformin"}),
    "A10BD13": frozenset({"metformin", "alogliptin"}),
    "C09DX04": frozenset({"valsartan", "sacubitril"}),
    "G04CA52": frozenset({"tamsulosin", "dutasteride"}),
    "G04CA53": frozenset({"solifenacin", "tamsulosin"}),
    "J01EE01": frozenset({"trimethoprim", "sulfamethoxazole"}),
    "J05AR03": frozenset({"emtricitabine", "tenofovir disoproxil"}),
    "J05AR10": frozenset({"ritonavir", "lopinavir"}),
    "J05AR14": frozenset({"darunavir", "cobicistat"}),
    "N02AJ13": frozenset({"tramadol", "acetaminophen"}),
    "N02AX52": frozenset({"tramadol", "acetaminophen"}),
    "R03AK06": frozenset({"salmeterol", "fluticasone"}),
    "R03AK07": frozenset({"formoterol", "budesonide"}),
    "R03AK08": frozenset({"beclomethasone", "formoterol"}),
    "R03AK10": frozenset({"fluticasone", "vilanterol"}),
    "R03AL02": frozenset({"ipratropium", "albuterol"}),
    "R03AL06": frozenset({"olodaterol", "tiotropium"}),
    "V03AE04": frozenset({"magnesium carbonate", "calcium acetate"}),
}
COMBINATION_NOTES = {
    "J05AR10": "The ATC name includes oral. That word is not copied to route_concept_id.",
    "N02AJ13": "The ATC name uses paracetamol. The official target name is acetaminophen.",
    "N02AX52": "The ATC source concept is historical. The ATC name uses paracetamol. The official target name is acetaminophen.",
    "R03AK08": "The ATC name uses beclometasone. The official target name is beclomethasone.",
    "R03AK10": "The ATC name specifies fluticasone furoate. The official ingredient target is fluticasone and does not preserve the ester.",
    "R03AL02": "The ATC name uses salbutamol. The official target name is albuterol.",
}
COMBINATION_LIMIT = (
    "The ATC name and the official ingredient targets name the same pair. "
    "Source descriptions name that pair or a brand of that pair. "
    "No current standard Drug concept with the dose-free combination name was found. "
    "Each confirmed ingredient is kept. Strength and form in the description are not used."
)

# Hospital 2 route text, reviewed against current standard Route concepts.
H2_ROUTES = [
    ("vía oral", 4132161, "Oral", "equivalent_mapping", "The text and the standard concept both mean oral."),
    ("vía intravenosa", 4171047, "Intravenous", "equivalent_mapping", "The text and the standard concept both mean intravenous."),
    ("perfusión intravenosa", 4171047, "Intravenous", "broader_mapping", "The infusion method is not preserved. The route kept is intravenous."),
    ("vía subcutánea", 4142048, "Subcutaneous", "equivalent_mapping", "The text and the standard concept both mean subcutaneous."),
    ("vía inhalatoria", 40486069, "Respiratory tract", "broader_mapping", "No current standard Route concept named inhalation was found. Respiratory tract is broader and does not preserve inhalation as the method."),
    ("nebulización", 0, "", "unmapped", "No current standard Route concept was identified for nebulization. A Procedure concept is not used as route_concept_id."),
    ("vía transdérmica", 4262099, "Transdermal", "equivalent_mapping", "The text and the standard concept both mean transdermal."),
    ("uso cutáneo", 40490507, "Cutaneous", "equivalent_mapping", "The text means cutaneous. The broader Topical concept was not used."),
    ("vía bucal", 4181897, "Buccal", "equivalent_mapping", "The text and the standard concept both mean buccal."),
    ("vía sublingual", 4292110, "Sublingual", "equivalent_mapping", "The text and the standard concept both mean sublingual."),
    ("vía nasal", 4262914, "Nasal", "equivalent_mapping", "The text and the standard concept both mean nasal."),
    ("vía intramuscular", 4302612, "Intramuscular", "equivalent_mapping", "The text and the standard concept both mean intramuscular."),
    ("vía oftálmica", 4184451, "Ophthalmic", "equivalent_mapping", "The text and the standard concept both mean ophthalmic."),
    ("vía rectal", 4290759, "Rectal", "equivalent_mapping", "The text and the standard concept both mean rectal."),
    ("sonda nasogastrica", 4132711, "Nasogastric", "equivalent_mapping", "The text means nasogastric. The source spelling has no accent."),
]


def self_check_drug_exposure() -> None:
    """Fail if combination, route, identity, or interval rules are relaxed."""
    if len(CONFIRMED_COMBINATIONS) != 19 or any(len(names) != 2 for names in CONFIRMED_COMBINATIONS.values()):
        raise RuntimeError("The reviewed combination list is not 19 pairs.")
    if len(H2_ROUTES) != 15 or len({item[0] for item in H2_ROUTES}) != 15:
        raise RuntimeError("Hospital 2 does not have 15 distinct reviewed routes.")
    nebulization = next(item for item in H2_ROUTES if item[0] == "nebulización")
    infusion = next(item for item in H2_ROUTES if item[0] == "perfusión intravenosa")
    if nebulization[1] != 0 or infusion[3] != "broader_mapping":
        raise RuntimeError("Nebulization or intravenous infusion no longer follows the reviewed route rule.")
    disagreed = select_source_concepts(
        {
            "concepts": [_Id(10), _Id(20)],
            "basis_ids": {10, 20},
            "target_rows": [
                {"source_concept_id": 10, "relationship_id": "Maps to", "target_concept_id": 5, "counts_as_valid_standard": "yes", "target_domain_id": "Drug"},
                {"source_concept_id": 20, "relationship_id": "Maps to", "target_concept_id": 6, "counts_as_valid_standard": "yes", "target_domain_id": "Drug"},
            ],
        }
    )
    if disagreed["status"] != "ambiguous" or disagreed["selected_id"] is not None:
        raise RuntimeError("Disagreeing source concepts were reduced to one id.")
    store = _FakeStore(
        {
            1: _Concept(1, "metformin and sitagliptin", "ATC", "ATC", "4th level", "C", "A10BD07"),
            10: _Concept(10, "sitagliptin", "RxNorm", "Drug", "Ingredient", "S", "10"),
            11: _Concept(11, "metformin", "RxNorm", "Drug", "Ingredient", "S", "11"),
        }
    )
    analysis = {
        "concepts": [store.concept(1)],
        "verified": [store.concept(10), store.concept(11)],
        "unresolved": [],
        "target_rows": [
            {"source_concept_id": 1, "relationship_id": "Maps to", "target_concept_id": 10, "counts_as_valid_standard": "yes"},
            {"source_concept_id": 1, "relationship_id": "Maps to", "target_concept_id": 11, "counts_as_valid_standard": "yes"},
        ],
        "flags": ["official_one_to_many"],
        "source_selection": {"status": "selected", "selected_id": 1, "concept_ids": [1]},
    }
    records = _product_records(store, analysis, "Hospital 1", "ATC", "A10BD07", "JANUMET")
    if len(records) != 2 or {row["standard_target_concept_id"] for row in records} != {"10", "11"}:
        raise RuntimeError("A confirmed combination was not kept as one row per ingredient.")
    if any(row["target_concept_class"] != "Ingredient" for row in records):
        raise RuntimeError("A combination row used a class other than Ingredient.")
    ambiguous = {
        "concepts": [store.concept(1)],
        "verified": [store.concept(10), store.concept(11)],
        "unresolved": [],
        "target_rows": [],
        "flags": [],
        "source_selection": {"status": "selected", "selected_id": 1, "concept_ids": [1]},
    }
    # A code outside the reviewed list must not be split, even with two ingredients.
    refused = _product_records(store, ambiguous, "Hospital 1", "ATC", "Z99ZZ99", "example")
    if len(refused) != 1 or refused[0]["mapping_decision"] != "ambiguous" or refused[0]["standard_target_concept_id"] != "0":
        raise RuntimeError("An unreviewed multi-target code was split or a target was chosen.")
    classification = {
        "concepts": [store.concept(1)],
        "verified": [],
        "unresolved": [],
        "target_rows": [],
        "flags": [],
        "source_selection": {"status": "selected", "selected_id": 1, "concept_ids": [1]},
    }
    unmapped = _product_records(store, classification, "Hospital 1", "ATC", "Z00", "class only")
    if unmapped[0]["standard_target_concept_id"] != "0" or unmapped[0]["source_concept_id"] != "1":
        raise RuntimeError("An ATC class concept was used as drug_concept_id or the source concept was dropped.")
    try:
        require_bounds(_interval_row("2020-01-02", "2020-01-01", "", ""))
    except ValueError:
        pass
    else:
        raise RuntimeError("An end date before the start was accepted.")
    moved = identity_problems(
        official_person=2,
        official_visit=20,
        lineage_person=2,
        lineage_episode=20,
        lineage_file="farmacos_hospital1.csv",
        source_person=1,
        source_episode=10,
        source_file="farmacos_hospital1.csv",
        start_date="2020-01-15",
        visit_person=2,
        visit_start="2020-01-01",
        visit_end="2020-01-31",
    )
    if "person" not in moved or "episode" not in moved:
        raise RuntimeError("A drug row moved onto another patient and that patient's visit was accepted.")
    outside = identity_problems(
        official_person=1,
        official_visit=10,
        lineage_person=1,
        lineage_episode=10,
        lineage_file="farmacos_hospital1.csv",
        source_person=1,
        source_episode=10,
        source_file="farmacos_hospital1.csv",
        start_date="2020-02-01",
        visit_person=1,
        visit_start="2020-01-01",
        visit_end="2020-01-31",
    )
    if "visit_window" not in outside:
        raise RuntimeError("A prescription start outside the derived visit was accepted.")
    if not optional_field_problems({"quantity": 1, "days_supply": None, "stop_reason": None, "refills": None, "lot_number": None, "provider_id": None, "visit_detail_id": None, "dose_unit_source_value": None}):
        raise RuntimeError("An invented quantity was accepted.")
    _self_check_field_mutations()
    if _relationship_label({"target_rows": []}, "10", 10) != "direct standard concept":
        raise RuntimeError("A direct standard concept was labeled as Maps to.")
    if _relationship_label({"target_rows": []}, "10", 20) != "":
        raise RuntimeError("A missing relationship was labeled as Maps to.")


class _Id:
    def __init__(self, concept_id: int) -> None:
        self.concept_id = concept_id


class _Concept:
    def __init__(self, concept_id, concept_name, vocabulary_id, domain_id, concept_class_id, standard_concept, concept_code) -> None:
        self.concept_id = concept_id
        self.concept_name = concept_name
        self.vocabulary_id = vocabulary_id
        self.domain_id = domain_id
        self.concept_class_id = concept_class_id
        self.standard_concept = standard_concept
        self.concept_code = concept_code

    def is_standard(self) -> bool:
        return self.standard_concept == "S"


class _FakeStore:
    def __init__(self, concepts: dict) -> None:
        self._concepts = concepts

    def concept(self, concept_id: int):
        return self._concepts.get(concept_id)


def _interval_row(start: str, end: str, start_clock: str, end_clock: str) -> dict:
    return {
        "hospital": "Hospital 1",
        "source_file": "farmacos_hospital1.csv",
        "source_row": 2,
        "start_status": "date",
        "end_status": "date",
        "start_date": start,
        "end_date": end,
        "start_clock": start_clock,
        "end_clock": end_clock,
    }


def require_bounds(row: dict) -> dict:
    """Stop when a required start or end is missing, invalid, or reversed."""
    context = f"{row['hospital']} ({row['source_file']}, row {row['source_row']})"
    if row["start_status"] in {"", "empty", "invalid"} or row["start_date"] == "":
        raise ValueError(f"{context}: the prescription start date is missing or invalid. The transformation stopped.")
    if row["end_status"] in {"", "empty", "invalid"} or row["end_date"] == "":
        raise ValueError(f"{context}: the prescription end date is missing or invalid. The transformation stopped.")
    start_clock = parse_clock_time(row["start_clock"], f"{context}, start time") if row["start_clock"] else ""
    end_clock = parse_clock_time(row["end_clock"], f"{context}, end time") if row["end_clock"] else ""
    start_date = datetime.strptime(row["start_date"], "%Y-%m-%d").date()
    end_date = datetime.strptime(row["end_date"], "%Y-%m-%d").date()
    if start_clock and end_clock:
        start_at = datetime.combine(start_date, datetime.strptime(start_clock, "%H:%M:%S").time())
        end_at = datetime.combine(end_date, datetime.strptime(end_clock, "%H:%M:%S").time())
        if end_at < start_at:
            raise ValueError(f"{context}: the prescription end is before the start. The transformation stopped.")
        comparison = "datetime"
    else:
        if end_date < start_date:
            raise ValueError(f"{context}: the prescription end date is before the start date. The transformation stopped.")
        comparison = "date_only_missing_clock" if start_clock or end_clock else "date"
    return {
        "start_date": start_date.isoformat(),
        "start_clock": start_clock or "",
        "end_date": end_date.isoformat(),
        "end_clock": end_clock or "",
        "comparison": comparison,
    }


def identity_problems(
    official_person,
    official_visit,
    lineage_person,
    lineage_episode,
    lineage_file,
    source_person,
    source_episode,
    source_file,
    start_date,
    visit_person,
    visit_start,
    visit_end,
) -> list[str]:
    """A row must keep the source patient and episode, and start inside that visit."""
    problems = []
    if int(official_person) != int(source_person) or int(lineage_person) != int(source_person):
        problems.append("person")
    if int(official_visit) != int(source_episode) or int(lineage_episode) != int(source_episode):
        problems.append("episode")
    if str(lineage_file) != str(source_file):
        problems.append("source_file")
    if visit_person is None or int(visit_person) != int(source_person):
        problems.append("visit_person")
    if visit_start is None or visit_end is None or not (str(visit_start) <= str(start_date) <= str(visit_end)):
        problems.append("visit_window")
    return problems


def _blank(value) -> str:
    return "" if _is_na(value) else str(value)


def temporal_problems(source: dict, official: dict) -> list[str]:
    """Compare official dates and clocks with the original prescription."""
    problems = []
    if _blank(official.get("drug_exposure_start_date")) != source["start_date"]:
        problems.append("start_date")
    if _blank(official.get("drug_exposure_end_date")) != source["end_date"]:
        problems.append("end_date")
    if _blank(official.get("verbatim_end_date")) != source["end_date"]:
        problems.append("verbatim_end_date")
    for clock_key, date_key, field in (
        ("start_clock", "start_date", "drug_exposure_start_datetime"),
        ("end_clock", "end_date", "drug_exposure_end_datetime"),
    ):
        actual = official.get(field)
        clock = source.get(clock_key) or ""
        if clock:
            expected = f"{source[date_key]} {clock}"
            if _blank(actual) != expected:
                problems.append(field)
            if clock == "00:00:00" and "00:00:00" not in _blank(actual):
                problems.append(f"{field}_midnight")
        elif not _is_na(actual) and _blank(actual) != "":
            problems.append(f"{field}_invented")
    start_clock = source.get("start_clock") or ""
    end_clock = source.get("end_clock") or ""
    start_text = _blank(official.get("drug_exposure_start_datetime"))
    end_text = _blank(official.get("drug_exposure_end_datetime"))
    if start_clock and end_clock and start_text and end_text and end_text < start_text:
        problems.append("datetime_order")
    elif _blank(official.get("drug_exposure_end_date")) < _blank(official.get("drug_exposure_start_date")):
        problems.append("date_order")
    elif start_clock and end_clock and f"{source['end_date']} {end_clock}" < f"{source['start_date']} {start_clock}":
        problems.append("datetime_order")
    elif source["end_date"] < source["start_date"]:
        problems.append("date_order")
    return problems


def concept_link_problems(source: dict, official: dict, lineage: dict, product_rows: list[dict]) -> list[str]:
    """The official concept must be the lineage target and the dictionary source concept."""
    problems = []
    target_id = int(lineage["standard_target_concept_id"])
    if int(official["drug_concept_id"]) != target_id:
        problems.append("official_target")
    matches = [row for row in product_rows if int(row["standard_target_concept_id"]) == target_id]
    if len(matches) != 1:
        problems.append("dictionary_target")
    elif int(official["drug_source_concept_id"]) != int(matches[0]["source_concept_id"]) or int(lineage["source_concept_id"]) != int(matches[0]["source_concept_id"]):
        problems.append("source_concept")
    return problems


def route_link_problems(source: dict, official: dict, route_row: dict | None) -> list[str]:
    """route_concept_id must be the approved dictionary target, and the source text must stay."""
    problems = []
    if source["route"] == "":
        if not _is_na(official.get("route_concept_id")) or _blank(official.get("route_source_value")) != "":
            problems.append("missing_route")
        return problems
    if route_row is None:
        problems.append("route_dictionary")
        return problems
    if int(official["route_concept_id"]) != int(route_row["standard_route_concept_id"]):
        problems.append("route_concept")
    if _blank(official.get("route_source_value")) != source["route"]:
        problems.append("route_source")
    return problems


def lineage_source_problems(source: dict, lineage: dict) -> list[str]:
    """Every original column stored in the lineage must match the source cell."""
    problems = []
    raw = source["record"]
    for column in ORIGINAL_FIELDS:
        expected = "" if column not in raw or is_missing(raw.get(column, "")) else str(raw.get(column, ""))
        if _blank(lineage.get(column, "")) != expected:
            problems.append(column)
    return problems


def target_count_problems(expected_ids: list[int], seen_ids: list[int]) -> list[str]:
    """Compare target identifiers with their multiplicity, not only as a set."""
    expected = Counter(expected_ids)
    seen = Counter(seen_ids)
    problems = []
    for concept_id, count in expected.items():
        if seen[concept_id] != count:
            problems.append(f"target_{concept_id}")
    for concept_id in seen:
        if concept_id not in expected:
            problems.append(f"unexpected_{concept_id}")
    return problems


def lineage_id_problems(exposure_ids: list[int]) -> list[str]:
    """Each exposure identifier must appear once."""
    return [str(concept_id) for concept_id, count in Counter(exposure_ids).items() if count != 1]


def _self_check_field_mutations() -> None:
    """A changed date, clock, route, target, source concept, or lineage id must be detected."""
    source = {
        "start_date": "2020-01-02",
        "end_date": "2020-01-03",
        "start_clock": "00:00:00",
        "end_clock": "",
        "route": "vía oral",
        "code": "A10BA02",
        "record": {"NHC": "1", "FrecUso": "NULL", "code_ATC": "A10BA02"},
    }
    official = {
        "drug_exposure_start_date": "2020-01-02",
        "drug_exposure_start_datetime": "2020-01-02 00:00:00",
        "drug_exposure_end_date": "2020-01-03",
        "drug_exposure_end_datetime": None,
        "verbatim_end_date": "2020-01-03",
        "route_concept_id": 4132161,
        "route_source_value": "vía oral",
        "drug_concept_id": 1503297,
        "drug_source_concept_id": 21600001,
    }
    lineage = {
        "standard_target_concept_id": 1503297,
        "source_concept_id": 21600001,
        "NHC": "1",
        "FrecUso": "",
        "code_ATC": "A10BA02",
    }
    product_rows = [{"standard_target_concept_id": "1503297", "source_concept_id": "21600001"}]
    route_row = {"standard_route_concept_id": "4132161"}
    if temporal_problems(source, official) or concept_link_problems(source, official, lineage, product_rows) or route_link_problems(source, official, route_row) or lineage_source_problems(source, lineage):
        raise RuntimeError("The unchanged controlled row was reported as a mismatch.")
    changed_end = dict(official)
    changed_end["drug_exposure_end_date"] = "2020-01-01"
    changed_end["verbatim_end_date"] = "2020-01-01"
    if "end_date" not in temporal_problems(source, changed_end) or "date_order" not in temporal_problems(source, changed_end):
        raise RuntimeError("A changed end date was not detected.")
    changed_time = dict(official)
    changed_time["drug_exposure_start_datetime"] = "2020-01-02 08:00:00"
    if "drug_exposure_start_datetime" not in temporal_problems(source, changed_time):
        raise RuntimeError("A changed recorded time was not detected.")
    changed_route = dict(official)
    changed_route["route_concept_id"] = 0
    if "route_concept" not in route_link_problems(source, changed_route, route_row):
        raise RuntimeError("A changed route concept was not detected.")
    changed_target = dict(official)
    changed_target["drug_concept_id"] = 1
    if "official_target" not in concept_link_problems(source, changed_target, lineage, product_rows):
        raise RuntimeError("An official target that disagrees with the lineage was not detected.")
    changed_source = dict(official)
    changed_source["drug_source_concept_id"] = 1
    if "source_concept" not in concept_link_problems(source, changed_source, lineage, product_rows):
        raise RuntimeError("A changed source concept was not detected.")
    if lineage_id_problems([1, 1]) != ["1"]:
        raise RuntimeError("A duplicated lineage reference was not detected.")
    if target_count_problems([10, 20], [10]) == [] or target_count_problems([10], [10, 99]) == []:
        raise RuntimeError("A missing or unexpected combination target was not detected.")


def optional_field_problems(row: dict) -> list[str]:
    return [column for column in NULL_FIELDS if row.get(column) is not None and not _is_na(row.get(column))]


def _is_na(value) -> bool:
    return value is None or (isinstance(value, float) and pd.isna(value)) or value is pd.NA


def _join(parts: list[str]) -> str:
    return " | ".join(part for part in parts if part)


def _source_view(store, selection: dict) -> dict:
    candidates = "|".join(str(concept_id) for concept_id in selection.get("concept_ids") or [])
    if selection.get("status") != "selected" or not selection.get("selected_id"):
        return {"id": "0", "name": "", "class_id": "", "candidates": candidates}
    concept = store.concept(selection["selected_id"])
    if concept is None:
        raise RuntimeError(f"Selected source concept {selection['selected_id']} is not in the vocabulary index.")
    return {
        "id": str(concept.concept_id),
        "name": concept.concept_name,
        "class_id": concept.concept_class_id,
        "candidates": candidates,
    }


def _relationship_label(analysis: dict, source_id: str, target_id: int) -> str:
    if source_id in {"", "0"}:
        return ""
    labels = [
        row["relationship_id"]
        for row in analysis.get("target_rows", [])
        if str(row["source_concept_id"]) == source_id
        and row["target_concept_id"] == target_id
        and row.get("counts_as_valid_standard") == "yes"
    ]
    if "Maps to" in labels:
        return "Maps to"
    if labels:
        return labels[0]
    if str(source_id) == str(target_id) and str(target_id) not in {"", "0"}:
        return "direct standard concept"
    return ""


def _base_limitations(analysis: dict, code: str) -> list[str]:
    parts = []
    if "historical_map_used" in analysis["flags"] or "historical_only" in analysis["flags"]:
        parts.append("historical_map_used")
    if analysis["unresolved"]:
        parts.append("unresolved_target_ids: " + "|".join(str(concept_id) for concept_id in analysis["unresolved"]))
    note = COMBINATION_NOTES.get(code, "")
    if note:
        parts.append(note)
    parts.append(
        "The original description may be a brand, a translation, or an abbreviation. A different description was not treated as a contradiction."
    )
    return parts


def _product_shell(hospital, vocabulary, code, descriptions, source, decision, evidence, limitations) -> dict:
    return {
        "hospital": hospital,
        "source_vocabulary": vocabulary,
        "source_code": code,
        "original_descriptions": descriptions,
        "source_concept_id": source["id"],
        "source_concept_name": source["name"],
        "source_concept_class": source["class_id"],
        "source_candidate_concept_ids": source["candidates"],
        "standard_target_concept_id": "0",
        "standard_target_concept_name": "",
        "target_vocabulary": "",
        "target_concept_class": "",
        "unresolved_target_concept_ids": "",
        "mapping_relationship": "",
        "mapping_decision": decision,
        "review_status": APPROVED,
        "mapping_evidence": evidence,
        "mapping_limitations": limitations,
        "athena_package_sha256": VOCABULARY_SHA256,
        "evaluation_date": EVALUATION_DATE,
    }


def _product_records(store, analysis: dict, hospital: str, vocabulary: str, code: str, descriptions: str) -> list[dict]:
    source = _source_view(store, analysis["source_selection"])
    unresolved = "|".join(str(concept_id) for concept_id in analysis["unresolved"])
    limitations = _join(_base_limitations(analysis, code))
    evidence = f"Candidate source concept ids: {source['candidates'] or 'none'}. Evaluation date {EVALUATION_DATE}."
    if not analysis["concepts"]:
        row = _product_shell(hospital, vocabulary, code, descriptions, source, "code_not_found", "The code is not a concept_code in the approved vocabulary.", limitations)
        return [row]
    if analysis["source_selection"]["status"] == "ambiguous":
        row = _product_shell(
            hospital, vocabulary, code, descriptions, source, "ambiguous",
            "Source concepts do not share the same targets. No source concept and no target were selected. " + evidence,
            limitations,
        )
        row["unresolved_target_concept_ids"] = unresolved
        return [row]
    drug_targets = sorted(
        (concept for concept in analysis["verified"] if concept.domain_id == "Drug"),
        key=lambda concept: concept.concept_id,
    )
    if analysis["unresolved"] and not drug_targets:
        row = _product_shell(
            hospital, vocabulary, code, descriptions, source, "unresolved_target",
            "A Maps to target is missing from the vocabulary. No standard Drug concept was selected. " + evidence,
            limitations,
        )
        row["unresolved_target_concept_ids"] = unresolved
        return [row]
    if vocabulary == "ATC" and code in CONFIRMED_COMBINATIONS:
        expected = CONFIRMED_COMBINATIONS[code]
        names = {concept.concept_name for concept in drug_targets}
        classes = {concept.concept_class_id for concept in drug_targets}
        if names != expected or classes != {"Ingredient"}:
            raise RuntimeError(
                f"{code}: the official Drug targets {names or 'none'} ({classes or 'none'}) "
                "do not match the reviewed ingredient pair. No target was chosen."
            )
        records = []
        for concept in drug_targets:
            if concept.concept_class_id not in DRUG_CLASSES:
                raise RuntimeError(f"{code}: {concept.concept_name} is not an accepted Drug class.")
            row = _product_shell(
                hospital, vocabulary, code, descriptions, source, "confirmed_combination",
                f"Official Maps to ingredient {concept.concept_name} ({concept.concept_id}). {evidence}",
                _join([COMBINATION_LIMIT, limitations]),
            )
            row["standard_target_concept_id"] = str(concept.concept_id)
            row["standard_target_concept_name"] = concept.concept_name
            row["target_vocabulary"] = concept.vocabulary_id
            row["target_concept_class"] = concept.concept_class_id
            row["mapping_relationship"] = _relationship_label(analysis, source["id"], concept.concept_id)
            row["unresolved_target_concept_ids"] = unresolved
            records.append(row)
        return records
    if len(drug_targets) > 1:
        row = _product_shell(
            hospital, vocabulary, code, descriptions, source, "ambiguous",
            "More than one standard Drug target exists and the code is not a reviewed combination. No target was selected. " + evidence,
            limitations,
        )
        row["unresolved_target_concept_ids"] = unresolved
        return [row]
    if len(drug_targets) == 1:
        concept = drug_targets[0]
        if concept.concept_class_id not in DRUG_CLASSES:
            raise RuntimeError(f"{code}: {concept.concept_name} has class {concept.concept_class_id}, which is not an accepted Drug class.")
        other = [item.concept_name for item in analysis["verified"] if item.domain_id != "Drug"]
        extra = f" Other standard targets were not used as drug_concept_id: {', '.join(other)}." if other else ""
        row = _product_shell(
            hospital, vocabulary, code, descriptions, source, "equivalent_mapping",
            f"Official target {concept.concept_name} ({concept.concept_id}), class {concept.concept_class_id}. {evidence}{extra}",
            limitations,
        )
        row["standard_target_concept_id"] = str(concept.concept_id)
        row["standard_target_concept_name"] = concept.concept_name
        row["target_vocabulary"] = concept.vocabulary_id
        row["target_concept_class"] = concept.concept_class_id
        row["mapping_relationship"] = _relationship_label(analysis, source["id"], concept.concept_id)
        row["unresolved_target_concept_ids"] = unresolved
        return [row]
    row = _product_shell(
        hospital, vocabulary, code, descriptions, source, "unmapped",
        "The source concept has no current standard Drug target. An ATC classification concept is not used as drug_concept_id. " + evidence,
        limitations,
    )
    row["unresolved_target_concept_ids"] = unresolved
    return [row]


def _descriptions_by_code(rows: list[dict]) -> dict:
    grouped = {}
    for row in rows:
        key = (row["hospital"], row["vocabulary"], row["code"])
        bucket = grouped.setdefault(key, [])
        if row["description"] and row["description"] not in bucket:
            bucket.append(row["description"])
    return {key: " | ".join(values) for key, values in grouped.items()}


def build_product_rows(store, rows: list[dict]) -> list[dict]:
    descriptions = _descriptions_by_code(rows)
    records = []
    for hospital, vocabulary, code in sorted(descriptions):
        text = descriptions[(hospital, vocabulary, code)]
        if code == "":
            source = {"id": "0", "name": "", "class_id": "", "candidates": ""}
            records.append(_product_shell(hospital, vocabulary, code, text, source, "code_not_found", "The source code is empty.", ""))
            continue
        analysis = analyze_code(store, vocabulary, code, "Drug")
        records.extend(_product_records(store, analysis, hospital, vocabulary, code, text))
    return records


def _ensure_concepts(store, concept_ids: set[int]) -> None:
    missing = {concept_id for concept_id in concept_ids if concept_id and store.concept(concept_id) is None}
    if missing:
        store.index_concept_ids(missing)


def _require_concept(store, concept_id: int, domain_id: str, expected_name: str | None = None):
    concept = store.concept(concept_id)
    if concept is None:
        raise RuntimeError(f"Concept {concept_id} is not in the vocabulary index.")
    if not concept.is_standard() or concept.domain_id != domain_id:
        raise RuntimeError(f"Concept {concept_id} ({concept.concept_name}) is not a current standard {domain_id} concept.")
    if expected_name is not None and concept.concept_name != expected_name:
        raise RuntimeError(f"Concept {concept_id} is named {concept.concept_name!r}, not {expected_name!r}.")
    if domain_id == "Drug" and concept.concept_class_id not in DRUG_CLASSES:
        raise RuntimeError(f"Concept {concept_id} has class {concept.concept_class_id}.")
    return concept


def _route_shell(hospital, vocabulary, value, source_id, source_name, decision, evidence, limitations) -> dict:
    return {
        "hospital": hospital,
        "source_vocabulary": vocabulary,
        "source_value": value,
        "source_concept_id": source_id,
        "source_concept_name": source_name,
        "standard_route_concept_id": "0",
        "standard_route_concept_name": "",
        "target_vocabulary": "",
        "mapping_relationship": "",
        "mapping_decision": decision,
        "review_status": APPROVED,
        "mapping_evidence": evidence,
        "mapping_limitations": limitations,
        "athena_package_sha256": VOCABULARY_SHA256,
        "evaluation_date": EVALUATION_DATE,
    }


def build_route_rows(store, rows: list[dict]) -> list[dict]:
    _ensure_concepts(store, {item[1] for item in H2_ROUTES if item[1]})
    records = []
    h1_values = sorted({row["route"] for row in rows if row["hospital"] == "Hospital 1" and row["route"]})
    for value in h1_values:
        records.append(_route_shell(
            "Hospital 1", "local", value, "0", "", "unmapped",
            "Local route identifier. Its meaning is not inferred from the number or from the drug.",
            "route_concept_id is 0 while the original identifier is kept.",
        ))
    observed_h2 = {row["route"] for row in rows if row["hospital"] == "Hospital 2" and row["route"]}
    known_h2 = {item[0] for item in H2_ROUTES}
    if observed_h2 != known_h2:
        raise RuntimeError(f"Hospital 2 routes changed. Extra {sorted(observed_h2 - known_h2)}. Missing {sorted(known_h2 - observed_h2)}.")
    for text, concept_id, name, decision, limitation in H2_ROUTES:
        if concept_id:
            concept = _require_concept(store, concept_id, "Route", name)
            row = _route_shell("Hospital 2", "local_text", text, "0", "", decision, "Reviewed route text. The route was not inferred from the drug product.", limitation)
            row["standard_route_concept_id"] = str(concept.concept_id)
            row["standard_route_concept_name"] = concept.concept_name
            row["target_vocabulary"] = concept.vocabulary_id
            row["mapping_relationship"] = "manual route mapping"
        else:
            row = _route_shell("Hospital 2", "local_text", text, "0", "", decision, "Reviewed route text. No standard Route concept was approved.", limitation)
        records.append(row)
    h3_values = sorted({row["route"] for row in rows if row["hospital"] == "Hospital 3" and row["route"]})
    for value in h3_values:
        analysis = analyze_code(store, "SNOMED", value, "Drug")
        source = _source_view(store, analysis["source_selection"])
        route_targets = sorted(
            (concept for concept in analysis["verified"] if concept.domain_id == "Route"),
            key=lambda concept: concept.concept_id,
        )
        procedures = [concept for concept in analysis["verified"] if concept.domain_id == "Procedure"]
        if not analysis["concepts"]:
            records.append(_route_shell("Hospital 3", "SNOMED", value, "0", "", "code_not_found", "The SNOMED route code was not found.", "route_concept_id is 0."))
            continue
        if analysis["source_selection"]["status"] == "ambiguous" or len(route_targets) > 1:
            records.append(_route_shell(
                "Hospital 3", "SNOMED", value, "0", "", "ambiguous",
                "The SNOMED route code does not have one agreed Route target.",
                "route_concept_id is 0. A target was not chosen.",
            ))
            continue
        if len(route_targets) == 1:
            concept = _require_concept(store, route_targets[0].concept_id, "Route", route_targets[0].concept_name)
            row = _route_shell(
                "Hospital 3", "SNOMED", value, source["id"], source["name"], "equivalent_mapping",
                f"Official SNOMED target {concept.concept_name} ({concept.concept_id}).",
                "The route was not inferred from the drug product.",
            )
            row["standard_route_concept_id"] = str(concept.concept_id)
            row["standard_route_concept_name"] = concept.concept_name
            row["target_vocabulary"] = concept.vocabulary_id
            row["mapping_relationship"] = _relationship_label(analysis, source["id"], concept.concept_id)
            records.append(row)
            continue
        procedure_text = ", ".join(f"{concept.concept_name} ({concept.concept_id})" for concept in procedures) or "none"
        records.append(_route_shell(
            "Hospital 3", "SNOMED", value, source["id"], source["name"], "unmapped",
            f"The official standard target is not a Route concept. Procedure targets: {procedure_text}.",
            "A Procedure concept is not stored as route_concept_id.",
        ))
    return records


def _mapping_frame(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=columns)
    for column in columns:
        frame[column] = frame[column].astype("string")
    return frame


def write_drug_dictionaries(store=None, rows: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    self_check_drug_exposure()
    rows = read_drug_rows() if rows is None else rows
    store = _usable_store(store, rows)
    products = build_product_rows(store, rows)
    routes = build_route_rows(store, rows)
    MAPPING_DIR.mkdir(parents=True, exist_ok=True)
    _mapping_frame(products, PRODUCT_COLUMNS).to_csv(PRODUCT_PATH, index=False)
    _mapping_frame(routes, ROUTE_COLUMNS).to_csv(ROUTE_PATH, index=False)
    return products, routes


def _load_dictionary(path: Path, columns: list[str]) -> list[dict]:
    if not path.is_file():
        raise RuntimeError(f"{path.name} is missing. Run python scripts/drug_exposure.py before the ETL.")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    if list(frame.columns) != columns:
        raise RuntimeError(f"{path.name} columns differ from the approved dictionary layout.")
    return frame.to_dict(orient="records")


def _same_rows(expected: list[dict], saved: list[dict], columns: list[str]) -> bool:
    def _key(row: dict):
        return tuple(row.get(column, "") for column in columns)
    return sorted(_key(row) for row in expected) == sorted(_key(row) for row in saved)


def _usable_store(store, rows: list[dict]):
    sample = next(row for row in rows if row["vocabulary"] == "ATC" and row["code"])
    frequency = next((row["frequency"] for row in rows if row["hospital"] == "Hospital 3" and row["frequency"].isdigit()), "")
    drug_ready = store is not None and bool(store.concepts_by_code(sample["vocabulary"], sample["code"]))
    frequency_ready = not frequency or (store is not None and bool(store.concepts_by_code("SNOMED", frequency)))
    if drug_ready and frequency_ready:
        return store
    return _open_store(rows)


def _verify_dictionary(store, products: list[dict], routes: list[dict]) -> None:
    package_sha = sha256_file(find_vocabulary_zip())
    if package_sha != VOCABULARY_SHA256:
        raise RuntimeError("The vocabulary package SHA-256 does not match the approved package.")
    drug_ids = {int(row["standard_target_concept_id"]) for row in products if row["standard_target_concept_id"] not in {"", "0"}}
    route_ids = {int(row["standard_route_concept_id"]) for row in routes if row["standard_route_concept_id"] not in {"", "0"}}
    source_ids = {
        int(row["source_concept_id"])
        for row in products + routes
        if row["source_concept_id"] not in {"", "0"}
    }
    _ensure_concepts(store, drug_ids | route_ids | source_ids)
    for row in products:
        if row["review_status"] != APPROVED or row["review_status"] == PENDING or row["mapping_decision"] not in PRODUCT_DECISIONS:
            raise RuntimeError(f"Drug dictionary row {row['source_code']} is not an approved decision.")
        if row["athena_package_sha256"] != VOCABULARY_SHA256 or row["evaluation_date"] != EVALUATION_DATE:
            raise RuntimeError(f"Drug dictionary row {row['source_code']} does not match the approved vocabulary package.")
        if row["source_concept_id"] not in {"", "0"}:
            source = store.concept(int(row["source_concept_id"]))
            if source is None or str(source.concept_code) != row["source_code"] or source.vocabulary_id != row["source_vocabulary"]:
                raise RuntimeError(f"Drug source concept for {row['source_code']} does not match the source code.")
        if row["standard_target_concept_id"] not in {"", "0"}:
            _require_concept(store, int(row["standard_target_concept_id"]), "Drug", row["standard_target_concept_name"])
            if row["mapping_decision"] == "confirmed_combination" and row["target_concept_class"] != "Ingredient":
                raise RuntimeError(f"{row['source_code']} combination target is not an Ingredient.")
        elif row["mapping_decision"] not in {"unmapped", "code_not_found", "ambiguous", "unresolved_target"}:
            raise RuntimeError(f"{row['source_code']} has no target but is marked {row['mapping_decision']}.")
    grouped = defaultdict(list)
    for row in products:
        grouped[(row["hospital"], row["source_code"])].append(row)
    for (hospital, code), items in grouped.items():
        if code not in CONFIRMED_COMBINATIONS:
            if any(item["mapping_decision"] == "confirmed_combination" for item in items):
                raise RuntimeError(f"{hospital} {code} is marked as a combination without a review.")
            continue
        names = {item["standard_target_concept_name"] for item in items}
        if names != CONFIRMED_COMBINATIONS[code]:
            raise RuntimeError(f"{hospital} {code} does not contain the reviewed ingredient pair.")
    for row in routes:
        if row["review_status"] != APPROVED or row["mapping_decision"] not in ROUTE_DECISIONS:
            raise RuntimeError(f"Route dictionary row {row['source_value']!r} is not an approved decision.")
        if row["athena_package_sha256"] != VOCABULARY_SHA256 or row["evaluation_date"] != EVALUATION_DATE:
            raise RuntimeError("A route dictionary row does not match the approved vocabulary package.")
        if row["standard_route_concept_id"] not in {"", "0"}:
            _require_concept(store, int(row["standard_route_concept_id"]), "Route", row["standard_route_concept_name"])
        elif row["mapping_decision"] not in {"unmapped", "code_not_found", "ambiguous"}:
            raise RuntimeError(f"Route {row['source_value']!r} has no concept but is marked {row['mapping_decision']}.")


def _frequency_lookup(store, rows: list[dict]) -> dict:
    found = {}
    codes = sorted({row["frequency"] for row in rows if row["hospital"] == "Hospital 3" and row["frequency"]})
    for code in codes:
        analysis = analyze_code(store, "SNOMED", code, "Drug")
        selection = analysis["source_selection"]
        standards = [concept for concept in analysis["verified"] if concept.is_standard()]
        if selection["status"] == "selected" and len(standards) == 1:
            source = store.concept(selection["selected_id"])
            target = standards[0]
            found[code] = {
                "source_id": source.concept_id,
                "source_name": source.concept_name,
                "standard_id": target.concept_id,
                "standard_name": target.concept_name,
            }
        else:
            found[code] = {"source_id": 0, "source_name": "", "standard_id": 0, "standard_name": ""}
    return found


def _clinical_duplicate_keys(rows: list[dict]) -> set:
    counts = Counter(
        (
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
        for row in rows
    )
    return {key for key, count in counts.items() if count > 1}


def _clock_text(date_text: str, clock: str):
    if not clock:
        return None
    return f"{date_text} {clock}"


def _issue(issue_type: str, category: str, row: dict, when: str, description: str) -> dict:
    return {
        "severity": "WARNING",
        "issue_category": category,
        "issue_type": issue_type,
        "hospital": row["hospital"],
        "person_id": row["person_id"],
        "visit_occurrence_id": row["episode_id"],
        "source_table": row["source_file"],
        "source_row": row["source_row"],
        "event_datetime": when,
        "description": description,
    }


def build_drug_exposure(person_df: pd.DataFrame, visit_df: pd.DataFrame, store=None):
    """Return DRUG_EXPOSURE, its lineage, warnings, and summary counts."""
    # Read source data and approved drug dictionaries
    self_check_drug_exposure()
    rows = read_drug_rows()
    store = _usable_store(store, rows)
    expected_products = build_product_rows(store, rows)
    expected_routes = build_route_rows(store, rows)
    products = _load_dictionary(PRODUCT_PATH, PRODUCT_COLUMNS)
    routes = _load_dictionary(ROUTE_PATH, ROUTE_COLUMNS)
    if not _same_rows(expected_products, products, PRODUCT_COLUMNS) or not _same_rows(expected_routes, routes, ROUTE_COLUMNS):
        raise RuntimeError("The saved drug dictionaries do not match the current Athena review. They were not used.")
    _verify_dictionary(store, products, routes)

    # Map source codes to standard concepts
    product_map = defaultdict(list)
    for row in products:
        product_map[(row["hospital"], row["source_vocabulary"], row["source_code"])].append(row)
    route_map = {(row["hospital"], row["source_value"]): row for row in routes}
    frequencies = _frequency_lookup(store, rows)
    duplicate_keys = _clinical_duplicate_keys(rows)
    deaths = load_death_index()
    visits = {
        int(row.visit_occurrence_id): {
            "person_id": int(row.person_id),
            "start": str(row.visit_start_date),
            "end": str(row.visit_end_date),
        }
        for row in visit_df.itertuples(index=False)
    }

    # Build OMOP records and record data quality issues
    built = []
    issues = []
    end_after_visit = Counter()
    end_after_death = Counter()
    for row in rows:
        bounds = require_bounds(row)
        targets = product_map.get((row["hospital"], row["vocabulary"], row["code"]))
        if not targets:
            raise RuntimeError(f"{row['hospital']} code {row['code']!r} is missing from the drug dictionary.")
        if row["route"]:
            route = route_map.get((row["hospital"], row["route"]))
            if route is None:
                raise RuntimeError(f"{row['hospital']} route {row['route']!r} is missing from the route dictionary.")
            route_concept = None if route["standard_route_concept_id"] in {"", "0"} else int(route["standard_route_concept_id"])
            if route["mapping_decision"] == "unmapped" or route["standard_route_concept_id"] in {"", "0"}:
                route_concept = 0
            route_source = row["route"]
        else:
            route = None
            route_concept = None
            route_source = None
        if row["hospital"] == "Hospital 3":
            sig = None
            if row["frequency"]:
                frequency = frequencies.get(row["frequency"], {"source_id": 0, "source_name": "", "standard_id": 0, "standard_name": ""})
            else:
                frequency = {"source_id": None, "source_name": "", "standard_id": None, "standard_name": ""}
        else:
            sig = row["frequency"] or None
            frequency = {"source_id": None, "source_name": "", "standard_id": None, "standard_name": ""}
        duplicate = (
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
        ) in duplicate_keys
        visit = visits.get(row["episode_id"])
        if visit and bounds["end_date"] > visit["end"]:
            end_after_visit[row["hospital"]] += 1
        death = deaths.get(row["person_id"])
        end_event = {"event_date": datetime.strptime(bounds["end_date"], "%Y-%m-%d").date(), "event_time": bounds["end_clock"]}
        if death is not None and _event_after_death(end_event, death):
            end_after_death[row["hospital"]] += 1
        official_ids = "|".join(
            item["standard_target_concept_id"]
            for item in sorted(targets, key=lambda item: int(item["standard_target_concept_id"] or 0))
            if item["standard_target_concept_id"] not in {"", "0"}
        )
        for target in targets:
            built.append({
                "hospital": row["hospital"],
                "source_file": row["source_file"],
                "source_row": row["source_row"],
                "person_id": row["person_id"],
                "drug_concept_id": int(target["standard_target_concept_id"]),
                "drug_exposure_start_date": bounds["start_date"],
                "drug_exposure_start_datetime": _clock_text(bounds["start_date"], bounds["start_clock"]),
                "drug_exposure_end_date": bounds["end_date"],
                "drug_exposure_end_datetime": _clock_text(bounds["end_date"], bounds["end_clock"]),
                "verbatim_end_date": bounds["end_date"],
                "drug_type_concept_id": 0,
                "stop_reason": None,
                "refills": None,
                "quantity": None,
                "days_supply": None,
                "sig": sig,
                "route_concept_id": route_concept,
                "lot_number": None,
                "provider_id": None,
                "visit_occurrence_id": row["episode_id"],
                "visit_detail_id": None,
                "drug_source_value": row["code"],
                "drug_source_concept_id": int(target["source_concept_id"]),
                "route_source_value": route_source,
                "dose_unit_source_value": None,
                "record": row["record"],
                "prescription_id": row["prescription_id"],
                "episode_id": row["episode_id"],
                "source_vocabulary": row["vocabulary"],
                "source_code": row["code"],
                "description": row["description"],
                "local_medication_code": row["local_code"],
                "start_date": bounds["start_date"],
                "start_time": bounds["start_clock"],
                "end_date": bounds["end_date"],
                "end_time": bounds["end_clock"],
                "time_comparison": bounds["comparison"],
                "route_text": row["route"],
                "frequency_text": row["frequency"],
                "treatment_duration": row["duration"],
                "sum_min": row["sum_min"],
                "sum_max": row["sum_max"],
                "source_concept_id": int(target["source_concept_id"]),
                "source_candidate_concept_ids": target["source_candidate_concept_ids"],
                "standard_target_concept_id": int(target["standard_target_concept_id"]),
                "official_target_concept_ids": official_ids,
                "unresolved_target_concept_ids": target["unresolved_target_concept_ids"],
                "mapping_relationship": target["mapping_relationship"],
                "mapping_decision": target["mapping_decision"],
                "mapping_evidence": target["mapping_evidence"],
                "mapping_limitations": target["mapping_limitations"],
                "mapping_method": target["mapping_decision"],
                "review_status": target["review_status"],
                "possible_duplicate": "yes" if duplicate else "no",
                "frequency_source_concept_id": frequency["source_id"],
                "frequency_source_concept_name": frequency["source_name"],
                "frequency_standard_concept_id": frequency["standard_id"],
                "frequency_standard_concept_name": frequency["standard_name"],
                "route_decision": None if route is None else route["mapping_decision"],
            })
        when = _clock_text(bounds["start_date"], bounds["start_clock"]) or bounds["start_date"]
        decision = targets[0]["mapping_decision"]
        if decision == "code_not_found":
            issues.append(_issue("DRUG_CODE_NOT_FOUND", "MAPPING", row, when, f"Code {row['code'] or '(empty)'} was not found in the vocabulary."))
        elif decision == "ambiguous":
            issues.append(_issue("DRUG_MAPPING_AMBIGUOUS", "MAPPING", row, when, f"Code {row['code']} has no single agreed Drug target."))
        elif decision == "unresolved_target":
            issues.append(_issue("DRUG_MAPPING_TARGET_UNRESOLVED", "MAPPING", row, when, f"Code {row['code']} has a Maps to target that is not in the vocabulary."))
        elif decision == "unmapped":
            issues.append(_issue("DRUG_UNMAPPED", "MAPPING", row, when, f"Code {row['code']} has no current standard Drug target."))
        if any(item["unresolved_target_concept_ids"] for item in targets) and decision not in {"unresolved_target", "code_not_found"}:
            issues.append(_issue("DRUG_MAPPING_TARGET_UNRESOLVED", "MAPPING", row, when, f"Code {row['code']} has an additional unresolved Maps to target."))
        if any("historical_map_used" in item["mapping_limitations"] for item in targets):
            issues.append(_issue("DRUG_HISTORICAL_MAPPING_USED", "MAPPING", row, when, f"Code {row['code']} uses a historical source concept."))
        if row["route"] and route_concept == 0:
            issues.append(_issue("DRUG_ROUTE_UNMAPPED", "MAPPING", row, when, f"Route {row['route']!r} is present and has no standard Route concept."))
        if duplicate:
            issues.append(_issue("DRUG_POSSIBLE_DUPLICATE", "SOURCE", row, when, "The prescription repeats patient, episode, drug, dates, frequency, and route."))
        if death is not None and _event_after_death(end_event, death):
            end_when = _clock_text(bounds["end_date"], bounds["end_clock"]) or bounds["end_date"]
            issues.append(_issue("DRUG_END_AFTER_DEATH", "SOURCE", row, end_when, "The prescription end is after the recorded death. The date was not clipped."))
    built.sort(key=lambda item: (HOSPITAL_RANK[item["hospital"]], item["source_file"], item["source_row"], item["drug_concept_id"]))
    for index, item in enumerate(built, start=1):
        item["drug_exposure_id"] = index
    stats = _summary(rows, built, issues, end_after_visit, end_after_death, duplicate_keys)
    stats["person_rows"] = len(person_df)
    return _drug_frame(built), _lineage_frame(built), issues, stats


def _summary(rows, built, issues, end_after_visit, end_after_death, duplicate_keys) -> dict:
    by_hospital = Counter(row["hospital"] for row in built)
    source_by_hospital = Counter(row["hospital"] for row in rows)
    mapped = Counter(row["hospital"] for row in built if row["drug_concept_id"] != 0)
    unmapped = Counter(row["hospital"] for row in built if row["drug_concept_id"] == 0)
    source_keys = {(row["hospital"], row["source_row"]) for row in rows}
    combination_sources = {
        (row["hospital"], row["source_row"])
        for row in built
        if row["mapping_decision"] == "confirmed_combination"
    }
    extra = len(built) - len(rows)
    route_standard = sum(1 for row in built if row["route_concept_id"] not in {None, 0})
    route_unmapped = sum(1 for row in built if row["route_concept_id"] == 0)
    route_missing = sum(1 for row in built if row["route_concept_id"] is None)
    sig_rows = sum(1 for row in built if row["sig"])
    prescriptions = defaultdict(set)
    for row in rows:
        prescriptions[(row["hospital"], row["prescription_id"])].add(row["source_row"])
    repeated = sum(1 for source_rows in prescriptions.values() if len(source_rows) > 1)
    return {
        "source_rows": len(rows),
        "rows": len(built),
        "extra_rows": extra,
        "by_hospital": dict(by_hospital),
        "source_by_hospital": dict(source_by_hospital),
        "mapped_rows": sum(mapped.values()),
        "mapped_by_hospital": dict(mapped),
        "unmapped_rows": sum(unmapped.values()),
        "unmapped_by_hospital": dict(unmapped),
        "combination_source_rows": len(combination_sources),
        "ambiguous_rows": sum(1 for row in issues if row["issue_type"] == "DRUG_MAPPING_AMBIGUOUS"),
        "route_standard_rows": route_standard,
        "route_unmapped_rows": route_unmapped,
        "route_missing_rows": route_missing,
        "sig_rows": sig_rows,
        "duplicate_groups": len(duplicate_keys),
        "duplicate_rows": sum(1 for row in rows if (
            row["hospital"], row["person_id"], row["episode_id"], row["code"], row["description"],
            row["start_date"], row["start_clock"], row["end_date"], row["end_clock"], row["frequency"], row["route"],
        ) in duplicate_keys),
        "repeated_prescriptions": repeated,
        "end_after_visit": dict(end_after_visit),
        "end_after_visit_rows": sum(end_after_visit.values()),
        "end_after_death": dict(end_after_death),
        "end_after_death_rows": sum(end_after_death.values()),
        "issue_counts": dict(Counter(item["issue_type"] for item in issues)),
        "source_keys": len(source_keys),
        "controlled_failure_checks": "passed",
    }


def _drug_frame(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    for column in ["drug_exposure_id", "person_id", "drug_concept_id", "drug_type_concept_id", "visit_occurrence_id", "drug_source_concept_id"]:
        frame[column] = frame[column].astype("Int64")
    for column in ["refills", "days_supply", "route_concept_id", "provider_id", "visit_detail_id"]:
        frame[column] = frame[column].astype("Int64")
    frame["quantity"] = frame["quantity"].astype("Float64")
    for column in ["drug_exposure_start_date", "drug_exposure_start_datetime", "drug_exposure_end_date", "drug_exposure_end_datetime", "verbatim_end_date", "stop_reason", "sig", "lot_number", "drug_source_value", "route_source_value", "dose_unit_source_value"]:
        frame[column] = frame[column].astype("string")
    return frame[DRUG_COLUMNS]


def _lineage_frame(rows: list[dict]) -> pd.DataFrame:
    records = []
    for row in rows:
        record = {}
        for column in ORIGINAL_FIELDS:
            value = row["record"].get(column, "")
            record[column] = "" if is_missing(value) else value
        for column in LINEAGE_EXTRA:
            record[column] = row.get(column, "")
        records.append(record)
    frame = pd.DataFrame(records, columns=LINEAGE_COLUMNS)
    for column in ["source_row", "drug_exposure_id", "person_id", "episode_id", "source_concept_id", "standard_target_concept_id", "frequency_source_concept_id", "frequency_standard_concept_id", "route_concept_id"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Int64")
    return frame


def validate_drug_exposure(drug_df, lineage_df, person_df, visit_df, store, stats: dict, check) -> None:
    """Blocking checks compare the output with the source files, Athena, and the dictionaries."""
    check("DRUG_EXPOSURE has the 23 official columns", list(drug_df.columns) == DRUG_COLUMNS, ", ".join(drug_df.columns))
    check(
        "DRUG_EXPOSURE primary keys are unique",
        drug_df["drug_exposure_id"].is_unique and drug_df["drug_exposure_id"].notna().all(),
        f"rows {len(drug_df)}",
    )
    required = ["drug_exposure_id", "person_id", "drug_concept_id", "drug_exposure_start_date", "drug_exposure_end_date", "drug_type_concept_id"]
    missing = [column for column in required if drug_df[column].isna().any() or (drug_df[column].astype("string").str.strip() == "").any()]
    check("Official required DRUG_EXPOSURE fields are present", not missing, ", ".join(missing) or "ok")
    check("drug_type_concept_id is 0", set(drug_df["drug_type_concept_id"].astype(int)) == {0}, "ok" if set(drug_df["drug_type_concept_id"].astype(int)) == {0} else "other values")
    invented = [column for column in NULL_FIELDS if drug_df[column].notna().any()]
    check("Quantity, dose, days_supply, refills, lot, provider, and stop reason stay empty", not invented, ", ".join(invented) or "ok")
    source_rows = read_drug_rows()
    products = _load_dictionary(PRODUCT_PATH, PRODUCT_COLUMNS)
    routes = _load_dictionary(ROUTE_PATH, ROUTE_COLUMNS)
    _verify_dictionary(store, products, routes)
    source_keys = {(row["hospital"], row["source_row"]) for row in source_rows}
    lineage_keys = set(zip(lineage_df["hospital"].astype(str), lineage_df["source_row"].astype(int)))
    check("Every medication source row is represented", source_keys == lineage_keys, f"source {len(source_keys)}, lineage keys {len(lineage_keys)}")
    output_ids = set(drug_df["drug_exposure_id"].astype(int))
    lineage_ids = set(lineage_df["drug_exposure_id"].astype(int))
    check("Lineage and DRUG_EXPOSURE identifiers match in both directions", output_ids == lineage_ids, f"output {len(output_ids)}, lineage {len(lineage_ids)}")
    person_ids = set(person_df["person_id"].astype(int))
    visit_person = {int(row.visit_occurrence_id): int(row.person_id) for row in visit_df.itertuples(index=False)}
    visit_window = {int(row.visit_occurrence_id): (str(row.visit_start_date), str(row.visit_end_date)) for row in visit_df.itertuples(index=False)}
    unknown_person = sorted({int(value) for value in drug_df["person_id"] if int(value) not in person_ids})
    unknown_visit = sorted({int(value) for value in drug_df["visit_occurrence_id"] if int(value) not in visit_person})
    check("DRUG_EXPOSURE person_id exists in PERSON", not unknown_person, str(unknown_person[:5]) or "ok")
    check("DRUG_EXPOSURE visit_occurrence_id exists in VISIT_OCCURRENCE", not unknown_visit, str(unknown_visit[:5]) or "ok")
    by_id = {int(row.drug_exposure_id): row for row in drug_df.itertuples(index=False)}
    source_by_key = {(row["hospital"], row["source_row"]): row for row in source_rows}
    product_map = defaultdict(list)
    for row in products:
        product_map[(row["hospital"], row["source_code"])].append(row)
    identity_errors = []
    temporal_errors = []
    concept_errors = []
    route_errors = []
    sig_errors = []
    lineage_errors = []
    combination_errors = []
    seen_targets = defaultdict(list)
    route_map = {(row["hospital"], row["source_value"]): row for row in routes}
    for lineage in lineage_df.itertuples(index=False):
        key = (lineage.hospital, int(lineage.source_row))
        source = source_by_key[key]
        official = by_id[int(lineage.drug_exposure_id)]
        official_values = official._asdict()
        lineage_values = lineage._asdict()
        visit_id = int(official.visit_occurrence_id)
        window = visit_window.get(visit_id)
        problems = identity_problems(
            official_person=int(official.person_id),
            official_visit=visit_id,
            lineage_person=int(lineage.person_id),
            lineage_episode=int(lineage.episode_id),
            lineage_file=lineage.source_file,
            source_person=source["person_id"],
            source_episode=source["episode_id"],
            source_file=source["source_file"],
            start_date=str(official.drug_exposure_start_date),
            visit_person=visit_person.get(visit_id),
            visit_start=None if window is None else window[0],
            visit_end=None if window is None else window[1],
        )
        if problems:
            identity_errors.append(f"{key}: {', '.join(problems)}")
        bounds = require_bounds(source)
        timed = dict(source)
        timed.update(bounds)
        time_problems = temporal_problems(timed, official_values)
        if str(official.drug_source_value) != source["code"]:
            time_problems.append("source_code")
        if time_problems:
            temporal_errors.append(f"{key}: {', '.join(time_problems)}")
        targets = product_map[(source["hospital"], source["code"])]
        seen_targets[key].append(int(lineage.standard_target_concept_id))
        link_problems = concept_link_problems(source, official_values, lineage_values, targets)
        if link_problems:
            concept_errors.append(f"{key}: {', '.join(link_problems)}")
        route_problems = route_link_problems(source, official_values, route_map.get((source["hospital"], source["route"])))
        if route_problems:
            route_errors.append(f"{key}: {', '.join(route_problems)}")
        original_problems = lineage_source_problems(source, lineage_values)
        if original_problems:
            lineage_errors.append(f"{key}: {', '.join(original_problems[:6])}")
        if source["hospital"] == "Hospital 3" and not _is_na(official.sig):
            sig_errors.append(str(key))
        if source["hospital"] != "Hospital 3":
            expected_sig = source["frequency"] or None
            actual_sig = None if _is_na(official.sig) else str(official.sig)
            if actual_sig != expected_sig:
                sig_errors.append(str(key))
    for key, source in source_by_key.items():
        expected_ids = [int(item["standard_target_concept_id"]) for item in product_map[(source["hospital"], source["code"])]]
        count_problems = target_count_problems(expected_ids, seen_targets.get(key, []))
        if count_problems:
            combination_errors.append(f"{key}: {', '.join(count_problems)}")
    duplicate_lineage = lineage_id_problems([int(value) for value in lineage_df["drug_exposure_id"]])
    check("Prescription identity and visit window are preserved", not identity_errors, "; ".join(identity_errors[:3]) or "ok")
    check("Original dates, clocks, and midnight values are preserved", not temporal_errors, "; ".join(temporal_errors[:3]) or "ok")
    check("Official concepts match the lineage and the dictionary", not concept_errors, "; ".join(concept_errors[:3]) or "ok")
    check("Routes agree with the route dictionary", not route_errors, "; ".join(route_errors[:3]) or "ok")
    check("Lineage original fields agree with the source", not lineage_errors, "; ".join(lineage_errors[:3]) or "ok")
    check("Frequency text is preserved and Hospital 3 sig stays empty", not sig_errors, "; ".join(sig_errors[:3]) or "ok")
    check("Combination targets are present once and no unexpected target was added", not combination_errors, "; ".join(combination_errors[:3]) or "ok")
    check("Each exposure ID appears once in the lineage", not duplicate_lineage, ", ".join(duplicate_lineage[:5]) or "ok")
    duplicate_output = lineage_df.duplicated(["hospital", "source_file", "source_row", "standard_target_concept_id"]).any()
    check("The ETL did not duplicate a source row and target", not duplicate_output, "ok" if not duplicate_output else "duplicate key")
    check("Medication source rows", stats["source_rows"] == 8134, str(stats["source_rows"]), blocking=False)
    check("Hospital 1 medication rows", stats["source_by_hospital"].get("Hospital 1") == 3275, str(stats["source_by_hospital"].get("Hospital 1")), blocking=False)
    check("Hospital 2 medication rows", stats["source_by_hospital"].get("Hospital 2") == 3064, str(stats["source_by_hospital"].get("Hospital 2")), blocking=False)
    check("Hospital 3 medication rows", stats["source_by_hospital"].get("Hospital 3") == 1795, str(stats["source_by_hospital"].get("Hospital 3")), blocking=False)
    check("Possible duplicate medication groups", stats["duplicate_groups"] == 80, str(stats["duplicate_groups"]), blocking=False)
    check("Possible duplicate medication rows", stats["duplicate_rows"] == 177, str(stats["duplicate_rows"]), blocking=False)
    check("Repeated prescription identifiers", stats["repeated_prescriptions"] == 416, str(stats["repeated_prescriptions"]), blocking=False)
    check("Prescription end dates beyond the derived visit", stats["end_after_visit_rows"] == 654, str(stats["end_after_visit"]), blocking=False)
    check("Controlled drug failure checks passed", stats["controlled_failure_checks"] == "passed", stats["controlled_failure_checks"])


def write_drug_sttm() -> None:
    """Add the DRUG_EXPOSURE sheet. The other sheets stay unchanged."""
    import openpyxl

    workbook = openpyxl.load_workbook(STTM_PATH)
    if "DRUG_EXPOSURE" in workbook.sheetnames:
        del workbook["DRUG_EXPOSURE"]
    sheet = workbook.create_sheet("DRUG_EXPOSURE")
    sheet.append([
        "Source hospital",
        "Source table",
        "Source field",
        "OMOP table",
        "OMOP field",
        "Transformation",
        "Vocabulary / mapping",
        "Notes / assumptions",
    ])

    def add(hospital, source, source_field, omop_field, transformation, vocabulary="", notes=""):
        sheet.append([
            hospital,
            source,
            None if source_field == "" else source_field,
            "DRUG_EXPOSURE",
            omop_field,
            transformation,
            None if vocabulary == "" else vocabulary,
            None if notes == "" else notes,
        ])

    layouts = [
        ("Hospital 1", "farmacos_hospital1.csv", "NHC", "idEpisodi", "code_ATC", "IniDiaPres", "IniHourPres", "FinDiaPres", "FinHourPres", "FrecUso", "idViaAdm", "ATC"),
        ("Hospital 2", "farmacos_hospital2.csv", "paciente_id", "episodio_id", "codigo_atc", "fecha_hora_inicio", "", "fecha_hora_fin", "", "frecuencia_farmaco", "via_administracion", "ATC"),
        ("Hospital 3", "farmacos_hospital3.csv", "id_px", "id_epi", "codi_snomed", "fecha_inicio", "", "fecha_fin", "", "frec_snomed", "route_snomed", "SNOMED"),
    ]
    for hospital, source, person, episode, code, start, start_time, end, end_time, frequency, route, vocabulary in layouts:
        add(hospital, source, "", "drug_exposure_id", "New integer after ordering by hospital, source file, source row, and target concept.", "", "Numbered from 1. A source row can produce more than one row for a confirmed combination.")
        add(hospital, source, person, "person_id", "Original patient identifier.", "", "The same identifier used in PERSON.")
        add(hospital, source, episode, "visit_occurrence_id", "Original episode identifier.", "", "The prescription start must fall inside this derived visit. The end may fall outside it.")
        add(hospital, source, code, "drug_source_value", "Original code, unchanged.", vocabulary, "Local drug names are not used as the source code.")
        add(hospital, source, code, "drug_source_concept_id", "Selected source concept from the approved dictionary.", vocabulary, "0 when the code is absent or the source concepts disagree. The lowest agreeing concept id is stored.")
        add(hospital, source, code, "drug_concept_id", "Standard Drug concept from drug_product_mapping.csv.", vocabulary, "0 when unmapped. An ATC class concept is not used. Ingredient is kept when the source does not support a more specific product.")
        add(hospital, source, start, "drug_exposure_start_date", "Original start date.", "", "Not clipped to the visit or the death date. A missing or invalid date stops the ETL.")
        if start_time:
            add(hospital, source, f"{start} + {start_time}", "drug_exposure_start_datetime", "Original date and clock together, including a recorded 00:00:00.", "", "Empty when IniHourPres is empty. No clock is invented.")
        elif hospital != "Hospital 1":
            add(hospital, source, start, "drug_exposure_start_datetime", "Clock from the original datetime, including 00:00:00.", "", "Empty when the source value has no clock.")
        add(hospital, source, end, "drug_exposure_end_date", "Original end date.", "", "Not inferred from treatment duration. Not clipped.")
        add(hospital, source, end, "verbatim_end_date", "Original end date as recorded.", "", "The source end date is present for every current row.")
        if end_time:
            add(hospital, source, f"{end} + {end_time}", "drug_exposure_end_datetime", "Original end date and clock together, including a recorded 00:00:00.", "", "Empty when FinHourPres is empty. No clock is invented.")
        else:
            add(hospital, source, end, "drug_exposure_end_datetime", "Clock from the original end datetime.", "", "Empty when the source value has no clock.")
        if hospital == "Hospital 3":
            add(hospital, source, frequency, "Not mapped", "SNOMED frequency code, source concept, and target stay in drug_lineage.csv.", "SNOMED", "sig is NULL for every Hospital 3 row. The code is not expanded into a dose.")
        else:
            add(hospital, source, frequency, "sig", "Original frequency text when one is present.", "", "Abbreviations are not expanded. Empty when the text is empty. sig is not assumed to be the complete instruction.")
        add(hospital, source, route, "route_source_value", "Original route text or code. Empty when the source route is empty.", vocabulary if hospital == "Hospital 3" else "", "No route is inferred from the drug product.")
        add(hospital, source, route, "route_concept_id", "Standard Route concept from drug_route_mapping.csv.", "Route", "0 when a route is present but unmapped. Empty when the route is missing. Procedure concepts are not used.")
    add("All hospitals", "", "", "drug_type_concept_id", "Set to 0.", "", "The source does not document prescription, dispensation, or administration.")
    for field, note in (
        ("stop_reason", "No stop reason is recorded."),
        ("refills", "No refill count is recorded."),
        ("quantity", "Quantity is not parsed from the drug name."),
        ("days_supply", "dias_tratamiento is not copied here and is not calculated."),
        ("lot_number", "No lot number is recorded."),
        ("provider_id", "No provider is recorded."),
        ("visit_detail_id", "Visit detail is not used."),
        ("dose_unit_source_value", "No dose unit is recorded."),
    ):
        add("All hospitals", "", "", field, "Empty.", "", note)
    add("Hospital 1", "farmacos_hospital1.csv", "idPrec", "Not mapped", "Original prescription id stays in the lineage.", "", "A repeated prescription id can contain more than one medication.")
    add("Hospital 1", "farmacos_hospital1.csv", "Descripcion_farmaco", "Not mapped", "Original description stays in the lineage and in the dictionary.", "", "A brand or a translation is not treated as a contradiction by itself.")
    add("Hospital 1", "farmacos_hospital1.csv", "Local_Drugname", "Not mapped", "Local code stays in the lineage.", "", "Numeric collisions with other vocabularies are not mappings.")
    add("Hospital 1", "farmacos_hospital1.csv", "DiaSumMin", "Not mapped", "Original date stays in the lineage.", "", "This is a date, not a dose.")
    add("Hospital 1", "farmacos_hospital1.csv", "DiaSumMax", "Not mapped", "Original date stays in the lineage.", "", "This is a date, not a dose.")
    add("Hospital 1", "farmacos_hospital1.csv", "dias_tratamiento", "Not mapped", "Original duration stays in the lineage.", "", "It is not days_supply and it is not used to invent an end date.")
    add("Hospital 2", "farmacos_hospital2.csv", "prescripcion_id", "Not mapped", "Original prescription id stays in the lineage.", "", "A repeated id is not a clinical duplicate by itself.")
    add("Hospital 2", "farmacos_hospital2.csv", "text_farmaco", "Not mapped", "Original description stays in the lineage and in the dictionary.", "", "A brand or a translation is not treated as a contradiction by itself.")
    add("Hospital 3", "farmacos_hospital3.csv", "id_drugp", "Not mapped", "Original prescription id stays in the lineage.", "", "Hospital 3 prescription ids are unique in the current file.")
    add("Hospital 3", "farmacos_hospital3.csv", "nom_drug", "Not mapped", "Original description stays in the lineage and in the dictionary.", "", "The SNOMED code supplies the official map.")
    workbook.save(STTM_PATH)


def main() -> None:
    rows = read_drug_rows()
    store = _open_store(rows)
    products, routes = write_drug_dictionaries(store, rows)
    write_drug_sttm()
    decisions = Counter(row["mapping_decision"] for row in products)
    print(f"Product dictionary rows: {len(products)}. Decisions: {dict(decisions)}")
    print(f"Route dictionary rows: {len(routes)}. Decisions: {dict(Counter(row['mapping_decision'] for row in routes))}")
    print(f"Wrote {PRODUCT_PATH.name}, {ROUTE_PATH.name}, and the DRUG_EXPOSURE STTM sheet.")


if __name__ == "__main__":
    main()
