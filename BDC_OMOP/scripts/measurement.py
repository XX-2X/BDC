"""Build OMOP CDM v5.4 MEASUREMENT from the laboratory files.

The ETL reads documentation/mappings/laboratory_test_mapping.csv and
laboratory_unit_mapping.csv. It does not search concept names.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pandas as pd

from assess_semantics import analyze_code
from data_quality import _event_after_death, load_death_index
from death import parse_clock_time
from explore_measurements import (
    RANGE_PAIR,
    RESULT_DECIMAL_POINT,
    RESULT_INTEGER,
    open_lab_index,
    read_lab_rows,
)
from person import is_missing
from vocabulary import AS_OF_DATE, find_vocabulary_zip

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAPPING_DIR = PROJECT_ROOT / "documentation" / "mappings"
TEST_MAPPING_PATH = MAPPING_DIR / "laboratory_test_mapping.csv"
UNIT_MAPPING_PATH = MAPPING_DIR / "laboratory_unit_mapping.csv"
CONVERSION_PATH = MAPPING_DIR / "laboratory_unit_conversion.csv"
PRESERVED_MEASUREMENT_PATH = (
    PROJECT_ROOT / "documentation" / "preservation" / "pre_unit_normalization" / "MEASUREMENT.csv"
)
STTM_PATH = PROJECT_ROOT / "documentation" / "STTM.xlsx"
H1_REVIEW_PATH = PROJECT_ROOT / "data" / "exploration" / "h1_lab_mapping_review.csv"

ATHENA_RELEASE = "Athena vocabulary package evaluated 20261129"
EVALUATION_DATE = "2026-11-29"
VOCABULARY_SHA256 = "c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248"
APPROVED_DECISIONS = {"equivalent_mapping", "broader_mapping", "official_loinc"}
NULL_MEASUREMENT_FIELDS = (
    "measurement_time",
    "operator_concept_id",
    "value_as_concept_id",
    "provider_id",
    "visit_detail_id",
    "measurement_event_id",
    "meas_event_field_concept_id",
)
OMOP_REQUIRED_COLUMNS = [
    "measurement_id",
    "person_id",
    "measurement_concept_id",
    "measurement_date",
    "measurement_type_concept_id",
]
PROJECT_REQUIRED_COLUMNS = [
    "value_as_number",
    "visit_occurrence_id",
    "measurement_source_value",
    "measurement_source_concept_id",
    "value_source_value",
]

HOSPITAL_ORDER = {"Hospital 1": 1, "Hospital 2": 2, "Hospital 3": 3}

MEASUREMENT_COLUMNS = [
    "measurement_id",
    "person_id",
    "measurement_concept_id",
    "measurement_date",
    "measurement_datetime",
    "measurement_time",
    "measurement_type_concept_id",
    "operator_concept_id",
    "value_as_number",
    "value_as_concept_id",
    "unit_concept_id",
    "range_low",
    "range_high",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "measurement_source_value",
    "measurement_source_concept_id",
    "unit_source_value",
    "unit_source_concept_id",
    "value_source_value",
    "measurement_event_id",
    "meas_event_field_concept_id",
]

REQUIRED_COLUMNS = OMOP_REQUIRED_COLUMNS + PROJECT_REQUIRED_COLUMNS

LINEAGE_COLUMNS = [
    "hospital",
    "source_file",
    "source_row",
    "measurement_id",
    "person_id",
    "episode_id",
    "request_id",
    "laboratory_code",
    "description",
    "measurement_date",
    "measurement_time",
    "result",
    "unit",
    "reference_range",
    "abnormality_flag",
    "source_concept_id",
    "standard_concept_id",
    "mapping_method",
    "mapping_status",
    "unit_mapping_method",
    "unit_mapping_status",
    "mapping_evidence",
    "mapping_limitations",
    "possible_duplicate",
    "original_numeric_value",
    "original_unit_concept_id",
    "normalized_numeric_value",
    "normalized_unit_concept_id",
    "conversion_rule",
    "conversion_factor",
    "conversion_offset",
    "conversion_applied",
]

CONVERSION_COLUMNS = [
    "rule_id",
    "hospital",
    "source_vocabulary",
    "source_code",
    "measurement_concept_id",
    "original_unit",
    "original_unit_concept_id",
    "target_unit",
    "target_unit_concept_id",
    "conversion_factor",
    "conversion_offset",
    "expected_affected_rows",
    "mathematical_equivalence",
    "evidence",
    "motivation",
]

TEST_MAPPING_COLUMNS = [
    "hospital",
    "local_code",
    "original_description",
    "clinical_meaning",
    "original_units",
    "standard_concept_id",
    "target_concept_code",
    "vocabulary_id",
    "concept_name",
    "mapping_evidence",
    "mapping_limitations",
    "mapping_decision",
    "review_status",
    "source_concept_id",
    "athena_release",
    "evaluation_date",
]

UNIT_MAPPING_COLUMNS = [
    "source_unit",
    "standard_ucum",
    "unit_concept_id",
    "concept_name",
    "mapping_decision",
    "conversion_factor",
    "unit_source_concept_policy",
    "mapping_evidence",
    "mapping_limitations",
    "athena_release",
    "evaluation_date",
]

# concept_id, official name, meaning, units, evidence, limitations, review status.
# Names are checked against Athena. A mismatch stops the dictionary write.
_APPROVED = "approved"
_PENDING = "pending_chatgpt_review"


def _manual(code, concept_id, name, meaning, units, evidence, limitations, status, decision):
    return {
        "code": code,
        "concept_id": concept_id,
        "name": name,
        "meaning": meaning,
        "units": tuple(units),
        "evidence": evidence,
        "limitations": limitations,
        "status": status,
        "decision": decision,
    }


def _approved_pair(code, concept_id, name, meaning, units, limitations):
    return _manual(
        code,
        concept_id,
        name,
        meaning,
        units,
        (
            "Approved by the measurement review for this source description. "
            f"Athena concept {concept_id} is {name}. "
            "The description, the unit, and the property were checked again in the current vocabulary. "
            "No specimen or method was added."
        ),
        limitations,
        _APPROVED,
        "equivalent_mapping",
    )


def _closed(code, concept_id, name, meaning, units, evidence, limitations, decision="equivalent_mapping"):
    if decision not in {"equivalent_mapping", "broader_mapping"}:
        raise RuntimeError(f"{code} has decision {decision}.")
    return _manual(code, concept_id, name, meaning, units, evidence, limitations, _APPROVED, decision)


_NO_SPECIMEN = "The source does not state a specimen or a method, and the target does not add one."
_UNIT_UNMAPPED_ACTIVITY = "U/L stays unmapped. The result and the range are not converted."
_MEQ = "mEq/L is not mapped to mmol/L. The result is not converted."
_TRUNCATED = "The source description is stored truncated. The target uses the abbreviation that is present in the source."
_SPECIMEN_DROPPED = "The source states a specimen. The target is the general measurement and does not repeat it."
_COUNT_109 = "The same local code also stores 109/L. That text is not mapped as a power of ten. The test target is unchanged."


MANUAL_MAPPINGS = [
    _approved_pair("LAB2407", 4230543, "Bilirubin, total measurement", "Total bilirubin", ("mg/dL",), _NO_SPECIMEN),
    _approved_pair("LAB1301", 4267147, "Platelet count", "Platelet count", ("109/L", "10^9/L"), _COUNT_109),
    _approved_pair("LAB1302", 37397923, "Mean platelet volume", "Mean platelet volume", ("fl",), "fl is an approved case difference from fL. The result is not converted."),
    _approved_pair("LAB1307", 4148615, "Neutrophil count", "Neutrophil count", ("109/L", "10^9/L"), _COUNT_109 + " The percent result is a different local code."),
    _approved_pair("LAB1306", 37398605, "Percentage neutrophils", "Neutrophil percentage", ("%",), "The unit is a percent. This is not the absolute count."),
    _approved_pair("LAB2422", 4149519, "Glucose measurement", "Glucose", ("mg/dL",), _NO_SPECIMEN),
    _approved_pair("LAB2467", 4324383, "Creatinine measurement", "Creatinine", ("mg/dL",), _NO_SPECIMEN),
    _approved_pair("LAB1314", 40480067, "Measurement of total hemoglobin concentration", "Hemoglobin", ("g/L",), "The target says total concentration. The source does not state a specimen."),
    _approved_pair("LAB1319", 4151358, "Hematocrit determination", "Hematocrit", ("L/L",), "The source unit is L/L. It is not converted to a percent."),
    _approved_pair("LAB1173", 4306239, "International normalized ratio", "INR", (), "No unit is recorded. INR is not mapped from the prothrombin-time percent or the ratio code."),
    _closed("LAB1100", 4245261, "Prothrombin time", "Prothrombin time", ("seg",), "The description says prothrombin time in seconds. seg is mapped to s without changing the number.", _NO_SPECIMEN),
    _closed("LAB1102", 4094436, "Fibrinogen measurement", "Fibrinogen", ("g/L",), "The source name is fibrinogen and the unit is a mass concentration.", _NO_SPECIMEN),
    _closed("LAB1308", 37399254, "Percentage lymphocytes", "Lymphocyte percentage", ("%",), "The cell name and the percent unit select the percentage, as with the approved neutrophil percentage.", "No specimen is stated or added."),
    _closed("LAB1309", 4254663, "Lymphocyte count", "Lymphocyte count", ("109/L", "10^9/L"), "The cell name and the per-litre count unit select the absolute count.", _COUNT_109),
    _closed("LAB1310", 37393321, "Percentage monocytes", "Monocyte percentage", ("%",), "The cell name and the percent unit select the percentage.", "No specimen is stated or added."),
    _closed("LAB1311", 4194332, "Monocyte count", "Monocyte count", ("109/L", "10^9/L"), "The cell name and the per-litre count unit select the absolute count.", _COUNT_109),
    _closed("LAB1312", 37399255, "Percentage eosinophils", "Eosinophil percentage", ("%",), "The cell name and the percent unit select the percentage.", "No specimen is stated or added."),
    _closed("LAB1313", 4216098, "Eosinophil count", "Eosinophil count", ("109/L", "10^9/L"), "The cell name and the per-litre count unit select the absolute count.", _COUNT_109),
    _closed("LAB1315", 37398606, "Percentage basophils", "Basophil percentage", ("%",), "The cell name and the percent unit select the percentage.", "No specimen is stated or added."),
    _closed("LAB1316", 4172647, "Basophil count", "Basophil count", ("109/L", "10^9/L"), "The cell name and the per-litre count unit select the absolute count.", _COUNT_109),
    _closed("LAB1318", 4254487, "Large unstained cell count", "Large unstained cell count", ("109/L", "10^9/L"), "LUC is the large-unstained-cell abbreviation and the unit is a count. Concepts that add blood or an automated method were not used.", _COUNT_109),
    _closed("LAB1321", 4182871, "Mean corpuscular hemoglobin determination", "Mean corpuscular hemoglobin", ("pg",), "HCM and the picogram unit identify mean corpuscular hemoglobin, not the concentration.", _TRUNCATED),
    _closed("LAB1322", 4290193, "Mean corpuscular hemoglobin concentration determination", "Mean corpuscular hemoglobin concentration", ("g/L",), "CCMH and g/L identify the concentration, not the picogram content.", _TRUNCATED),
    _closed("LAB1323", 4281085, "Red cell distribution width determination", "Red cell distribution width", ("%",), "ADE is the abbreviation in the source and the unit is a percent.", _TRUNCATED + " The target name includes red cell, which is part of that abbreviation."),
    _closed("LAB1324", 4016936, "Hemoglobin distribution, width determination", "Hemoglobin distribution width", ("g/L",), "HDW is the abbreviation in the source.", _TRUNCATED),
    _closed("LAB1326", 35609608, "Percentage band neutrophil count", "Band neutrophil percentage", ("%",), "Non-segmented neutrophils are band neutrophils. No separate current standard non-segmented concept was found. The absolute band count was not used because the unit is a percent.", "The target name contains both percentage and count. The source unit is a percent."),
    _closed("LAB1327", 37399255, "Percentage eosinophils", "Eosinophil percentage", ("%",), "The source names eosinophils and the unit is a percent.", "No specimen is stated or added."),
    _closed("LAB1328", 37398606, "Percentage basophils", "Basophil percentage", ("%",), "The source names basophils and the unit is a percent.", "No specimen is stated or added."),
    _closed("LAB1329", 37399254, "Percentage lymphocytes", "Lymphocyte percentage", ("%",), "The source names lymphocytes and the unit is a percent.", "No specimen is stated or added."),
    _closed("LAB1330", 37393321, "Percentage monocytes", "Monocyte percentage", ("%",), "The source names monocytes and the unit is a percent.", "No specimen is stated or added."),
    _closed("LAB1332", 37399296, "Percentage myelocyte count", "Myelocyte percentage", ("%",), "The source names myelocytes and the unit is a percent.", "The target name contains both percentage and count. The source unit is a percent."),
    _closed("LAB135", 4216632, "Bilirubin, direct measurement", "Direct bilirubin", ("mg/dL",), "The source says direct bilirubin. It is not mapped as conjugated bilirubin.", _NO_SPECIMEN),
    _closed("LAB1361", 4263581, "Reticulocyte count", "Reticulocyte count", ("10^9/L",), "The source names reticulocytes and the unit is a count.", "No specimen is stated or added."),
    _closed("LAB1782", 4097664, "Albumin measurement", "Albumin", ("g/L",), "The source names albumin and the unit is a mass concentration.", _NO_SPECIMEN),
    _closed("LAB2404", 4263457, "Aspartate aminotransferase measurement", "Aspartate aminotransferase", ("U/L",), "The source names aspartate aminotransferase. The trailing abbreviation is truncated.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2405", 4146380, "Alanine aminotransferase measurement", "Alanine aminotransferase", ("U/L",), "The source names alanine aminotransferase.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2406", 4289475, "Gamma glutamyl transferase measurement", "Gamma glutamyl transferase", ("U/L",), "The source names gamma glutamyl transpeptidase, the same enzyme as gamma glutamyl transferase.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2410", 4230636, "Alkaline phosphatase measurement", "Alkaline phosphatase", ("U/L",), "The source names alkaline phosphatase.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2419", 4012918, "Lactate dehydrogenase measurement", "Lactate dehydrogenase", ("U/L",), "The source names lactate dehydrogenase.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2469", 4008265, "Total cholesterol measurement", "Total cholesterol", ("mg/dL",), "The source says total cholesterol.", _NO_SPECIMEN),
    _closed("LAB2476", 4032789, "Triglycerides measurement", "Triglycerides", ("mg/dL",), "The source names triglycerides.", _NO_SPECIMEN),
    _closed("LAB2492", 4265595, "Creatine kinase measurement", "Creatine kinase", ("U/L",), "The source names creatine kinase.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2498", 4119650, "Total protein measurement", "Total protein", ("g/L",), "The source says total protein.", _NO_SPECIMEN),
    _closed("LAB2505", 4276028, "Amylase measurement", "Amylase", ("U/L",), "The source names amylase.", _UNIT_UNMAPPED_ACTIVITY),
    _closed("LAB2506", 44808695, "Measurement of lipase activity", "Lipase", ("U/L",), "The source names lipase. The target adds activity, which matches an unmapped U/L result.", "U/L is not mapped and the result is not converted."),
    _closed("LAB2507", 4097430, "Sodium measurement", "Sodium", ("mEq/L",), "The source names sodium.", _MEQ),
    _closed("LAB2508", 4245152, "Potassium measurement", "Potassium", ("mEq/L",), "The source names potassium.", _MEQ),
    _closed("LAB2509", 4188066, "Chloride measurement", "Chloride", ("mEq/L",), "The source names chloride.", _MEQ),
    _closed("LAB2511", 4216722, "Calcium measurement", "Calcium", ("mg/dL",), "The source names calcium and does not say ionized. The target is the general calcium measurement.", _NO_SPECIMEN),
    _closed("LAB2513", 4309023, "Phosphorus measurement", "Phosphorus", ("mg/dL",), "The source says phosphorus. It is not replaced by phosphate.", _NO_SPECIMEN),
    _closed("LAB2514", 4243005, "Magnesium measurement", "Magnesium", ("mg/dL",), "The source names magnesium.", _NO_SPECIMEN),
    _closed("LAB2575", 4208414, "C-reactive protein measurement", "C-reactive protein", ("mg/dL",), "The source says C-reactive protein and the abbreviation PCR.", _NO_SPECIMEN),
    _closed("LAB3070", 3019977, "pH of Arterial blood", "Arterial blood pH", (), "The source says arterial pH. The target states arterial blood.", "No unit is recorded."),
    _closed("LAB3074", 3009609, "Carbon dioxide, total [Moles/volume] in Arterial blood", "Arterial total carbon dioxide", ("mmol/L",), "The source says arterial total CO2 and the unit is mmol/L. A current standard concept states that quantity in arterial blood.", "The general blood concept and the calculated arterial concept were not used."),
    _closed("LAB3075", 4030916, "Base excess", "Arterial base excess", ("mmol/L",), "The source says arterial base excess. Arterial concepts add calculation, which the source does not state.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LAB3076", 4133759, "Standard bicarbonate measurement", "Arterial standard bicarbonate", ("mmol/L",), "The source says standard bicarbonate. Arterial bicarbonate concepts do not say standard.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LAB3077", 4013965, "Oxygen saturation measurement, arterial", "Arterial oxygen saturation", ("%",), "The source says arterial hemoglobin oxygen saturation. Pulse-oximetry and room-air concepts were not used.", "No method was added."),
    _closed("LAB3086", 3010140, "Carbon dioxide, total [Moles/volume] in Venous blood", "Venous total carbon dioxide", ("mmol/L",), "The source says venous total CO2 and the unit is mmol/L. A current standard concept states that quantity in venous blood.", "The general blood concept and the calculated venous concept were not used."),
    _closed("LAB3087", 4030916, "Base excess", "Venous base excess", ("mmol/L",), "The source says venous base excess. Venous concepts add calculation, which the source does not state.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LAB3088", 4133759, "Standard bicarbonate measurement", "Venous standard bicarbonate", ("mmol/L",), "The source says standard bicarbonate. Venous bicarbonate concepts do not say standard.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LAB3810", 4176561, "Ferritin measurement", "Ferritin", ("ng/mL",), "The source names ferritin.", _NO_SPECIMEN),
    _closed("LABAGAP", 4103762, "Anion gap measurement", "Anion gap", ("mmol/L",), "The source says anion gap in venous blood. Venous concepts add a 4-ion calculation, which the source does not state.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LABDDC", 37393605, "D-dimer level", "D-dimer", ("ng/mL",), "The source says quantitative serum D-dimer. No current standard concept states serum D-dimer without adding plasma or an immunoassay.", "Serum and the quantitative method are not in the target. Plasma concepts were not used.", "broader_mapping"),
    _closed("LABDDCC", 37393605, "D-dimer level", "D-dimer", ("ng/mL",), "The source says quantitative D-dimer.", "Serum is not stated on this code. The target does not add it."),
    _closed("LABLIMFAM", 4254663, "Lymphocyte count", "Lymphocyte count", ("10^9/L",), "The source names lymphocytes and the unit is a count.", "No specimen is stated or added."),
    _closed("LABMONOAM", 4194332, "Monocyte count", "Monocyte count", ("10^9/L",), "The source names monocytes and the unit is a count.", "No specimen is stated or added."),
    _closed("LABNEUTAM", 4148615, "Neutrophil count", "Neutrophil count", ("10^9/L",), "The source names neutrophils and the unit is a count.", "No specimen is stated or added."),
    _closed("LABPCTURU", 3046279, "Procalcitonin [Mass/volume] in Serum or Plasma", "Procalcitonin", ("ng/mL",), "The source says plasma procalcitonin and the unit is ng/mL.", "The concept system is serum or plasma. No plasma-only mass-concentration concept was used.", "broader_mapping"),
    _closed("LABPP", 4309023, "Phosphorus measurement", "Phosphorus", ("mg/dL",), "The source says plasma phosphorus. It is not replaced by phosphate. No plasma-only phosphorus concept was verified.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LABRPACBX", 3028653, "Carboxyhemoglobin/Hemoglobin.total in Arterial blood", "Carboxyhemoglobin", ("%",), "The source says arterial carboxyhemoglobin and the unit is a percent. The concept is that fraction in arterial blood.", _TRUNCATED),
    _closed("LABRPACL", 3031248, "Chloride [Moles/volume] in Arterial blood", "Chloride", ("mmol/L",), "The source says arterial chloride and the unit is mmol/L.", "No method was added."),
    _closed("LABRPACO2T", 3009609, "Carbon dioxide, total [Moles/volume] in Arterial blood", "Arterial total carbon dioxide", ("mmol/L",), "The source says arterial total CO2 and the unit is mmol/L. A current standard concept states that quantity in arterial blood.", "The general blood concept and the calculated arterial concept were not used."),
    _closed("LABRPAEXB", 4030916, "Base excess", "Arterial base excess", ("mmol/L",), "The source says arterial base excess. Arterial concepts add calculation, which the source does not state.", _SPECIMEN_DROPPED, "broader_mapping"),
    _closed("LABRPAGLU", 3031266, "Glucose [Mass/volume] in Arterial blood", "Arterial glucose", ("mg/dL",), "The source says arterial glucose and the unit is mg/dL.", "A glucometer concept was not used."),
    _closed("LABRPAHCT", 4151358, "Hematocrit determination", "Arterial hematocrit", ("%",), "The source says arterial hematocrit and the unit is a percent. Arterial hematocrit concepts add calculation, which the source does not state.", _SPECIMEN_DROPPED + " The percent is not converted.", "broader_mapping"),
    _closed("LABRPALAC", 4191725, "Arterial blood lactate level", "Arterial lactate", ("mg/dL",), "The source says arterial lactate and the target states arterial blood.", "No method is added."),
    _closed("LABRPAPH", 3019977, "pH of Arterial blood", "Arterial blood pH", (), "The source says arterial pH and the target states arterial blood.", "No unit is recorded."),
    _closed("LABRPASO2", 4013965, "Oxygen saturation measurement, arterial", "Arterial oxygen saturation", ("%",), "The source says arterial oxygen saturation. Pulse-oximetry and room-air concepts were not used.", _TRUNCATED),
    _closed("LABTPR", 46285118, "Prothrombin time ratio", "Prothrombin time ratio", (), "The source says prothrombin time ratio. It is not mapped to INR or to the seconds result.", "No unit is recorded."),
    _closed("LABWUPDWN", 4097620, "Platelet distribution width measurement", "Platelet distribution width", ("%",), "PDW is the abbreviation in the source and the unit is a percent. No current standard neonatal platelet-distribution concept was found.", "The source says neonates. Concepts that add blood or an automated count were not used.", "broader_mapping"),
]

EXCLUDED_PROBABLE = {
    "LAB3071": "The candidate name is Arterial carbon dioxide and does not state partial pressure. pCO2 is not mapped to it.",
    "LABRPAPCO2": "The candidate name is Arterial carbon dioxide and does not state partial pressure. pCO2 is not mapped to it.",
    "LABCHCM": "The name search selected total hemoglobin concentration. CHCM is a cell hemoglobin concentration, and that target was not verified.",
    "LABGF": "The description is truncated. The filtration unit is not an approved UCUM map. Glomerular filtration was not accepted as the calculated GFR concept.",
}

UNMAPPED_UNITS = {
    "109/L",
    "1012/L",
    "U/L",
    "mEq/L",
    "mL/min/1,73m2",
    "ml/min/1,73m2",
    "mOsm/kg",
    "Cèls/µL",
    "*",
}

APPROVED_UNIT_EQUIVALENCES = {
    "10^9/L": ("10*9/L", 9444),
    "10^12/L": ("10*12/L", 8734),
    "seg": ("s", 8555),
    "mmHg": ("mm[Hg]", 8876),
    "fl": ("fL", 8583),
    "g/dl": ("g/dL", 8713),
}

EXPECTED_EXACT_UNIT_ROWS = 6279
EXPECTED_NOTATION_UNIT_ROWS = 3793
EXPECTED_UNMAPPED_UNIT_ROWS = 1776
EXPECTED_MISSING_UNIT_ROWS = 370
EXPECTED_SOURCE_ROWS = 12218
EXPECTED_ROWS_BY_HOSPITAL = {"Hospital 1": 4292, "Hospital 2": 4050, "Hospital 3": 3876}
EXPECTED_H2_MAPPED_ROWS = 4050
EXPECTED_RANGES = 4019
EXPECTED_DUPLICATE_GROUPS = 6
EXPECTED_DUPLICATE_ROWS = 12
EXPECTED_AFTER_DEATH = 1897


def self_check_measurement() -> None:
    """A changed number, an inverted range, or a dropped row must be detected."""
    parsed = parse_reference("[ 1.50 - 2.00 ]")
    if parsed != ("1.50", "2.00", "ok"):
        raise RuntimeError(f"Reference range parsing changed a decimal: {parsed}")
    if parse_reference("[ 2 - 1 ]")[2] != "invalid_order":
        raise RuntimeError("A reversed reference range was accepted.")
    if parse_reference("") != ("", "", "empty"):
        raise RuntimeError("An empty reference range was treated as a number.")
    if parse_reference("n/a")[2] != "unparsed":
        raise RuntimeError("An unrecognized reference range was parsed.")
    if numbers_preserved("1.50", "1.5"):
        raise RuntimeError("A result with different source precision was accepted.")
    if not numbers_preserved("1.50", "1.50"):
        raise RuntimeError("The original numeric text was rejected.")
    source = [{"hospital": "Hospital 1", "source_row": 2}]
    output = [{"hospital": "Hospital 1", "source_row": 2}, {"hospital": "Hospital 1", "source_row": 3}]
    if not coverage_problems(source, output):
        raise RuntimeError("An output row without a source row was accepted.")
    codes = [item["code"] for item in MANUAL_MAPPINGS]
    if len(codes) != len(set(codes)):
        raise RuntimeError("A local code is in the manual mapping list twice.")
    approved = {
        "LAB2407": 4230543,
        "LAB1301": 4267147,
        "LAB1302": 37397923,
        "LAB1307": 4148615,
        "LAB1306": 37398605,
        "LAB2422": 4149519,
        "LAB2467": 4324383,
        "LAB1314": 40480067,
        "LAB1319": 4151358,
        "LAB1173": 4306239,
    }
    by_code = {item["code"]: item for item in MANUAL_MAPPINGS}
    for code, concept_id in approved.items():
        if code not in by_code or by_code[code]["concept_id"] != concept_id or by_code[code]["status"] != _APPROVED:
            raise RuntimeError(f"{code} is not the approved concept {concept_id}.")
    for item in MANUAL_MAPPINGS:
        if item["status"] != _APPROVED or item["decision"] not in {"equivalent_mapping", "broader_mapping"}:
            raise RuntimeError(f"{item['code']} is not a closed equivalent or broader mapping.")
    _self_check_relocated_measurement()
    _self_check_unit_conversion()


def _self_check_relocated_measurement() -> None:
    """A row moved onto another patient and that patient's visit must fail."""
    problems = _identity_problems(
        official_person=2,
        official_visit=20,
        lineage_person=2,
        lineage_episode=20,
        lineage_file="laboratorio_hospital1.csv",
        source_person=1,
        source_episode=10,
        source_file="laboratorio_hospital1.csv",
        measurement_date="2020-01-01",
        visit_start="2020-02-01",
        visit_end="2020-02-02",
    )
    if "person" not in problems or "episode" not in problems:
        raise RuntimeError("A measurement moved to another patient's valid visit was accepted.")
    clean = _identity_problems(
        official_person=1,
        official_visit=10,
        lineage_person=1,
        lineage_episode=10,
        lineage_file="laboratorio_hospital1.csv",
        source_person=1,
        source_episode=10,
        source_file="laboratorio_hospital1.csv",
        measurement_date="2020-01-01",
        visit_start="2020-01-01",
        visit_end="2020-01-02",
    )
    if clean:
        raise RuntimeError(f"An unchanged measurement was rejected: {clean}.")
    outside = _identity_problems(
        official_person=1,
        official_visit=10,
        lineage_person=1,
        lineage_episode=10,
        lineage_file="laboratorio_hospital1.csv",
        source_person=1,
        source_episode=10,
        source_file="laboratorio_hospital1.csv",
        measurement_date="2020-03-01",
        visit_start="2020-01-01",
        visit_end="2020-01-02",
    )
    if outside != ["visit_window"]:
        raise RuntimeError(f"A date outside the visit was not detected: {outside}.")


def _identity_problems(
    official_person,
    official_visit,
    lineage_person,
    lineage_episode,
    lineage_file,
    source_person,
    source_episode,
    source_file,
    measurement_date,
    visit_start,
    visit_end,
) -> list[str]:
    problems = []
    if int(official_person) != int(source_person) or int(lineage_person) != int(source_person):
        problems.append("person")
    if int(official_visit) != int(source_episode) or int(lineage_episode) != int(source_episode):
        problems.append("episode")
    if str(lineage_file) != str(source_file):
        problems.append("source_file")
    if visit_start is None or visit_end is None or not (str(visit_start) <= str(measurement_date) <= str(visit_end)):
        problems.append("visit_window")
    return problems


def parse_reference(text: str) -> tuple[str, str, str]:
    """Return the original limit texts and ok, empty, invalid_order, or unparsed."""
    if text == "":
        return "", "", "empty"
    match = RANGE_PAIR.fullmatch(text)
    if not match:
        return "", "", "unparsed"
    low, high = match.group(1), match.group(2)
    if Decimal(low) > Decimal(high):
        return "", "", "invalid_order"
    return low, high, "ok"


def numbers_preserved(original: str, stored: str) -> bool:
    if original != stored or original == "":
        return False
    return Decimal(original) == Decimal(stored)


def coverage_problems(source_rows: list[dict], output_rows: list[dict]) -> list[str]:
    source_keys = [(row["hospital"], int(row["source_row"])) for row in source_rows]
    output_keys = [(row["hospital"], int(row["source_row"])) for row in output_rows]
    problems = []
    if len(source_keys) != len(set(source_keys)):
        problems.append("repeated source key")
    if sorted(source_keys) != sorted(output_keys):
        problems.append("source and output keys differ")
    return problems


def _join(values: list[str]) -> str:
    return " | ".join(values)


def _blank_target() -> dict:
    return {
        "standard_concept_id": "0",
        "target_concept_code": "",
        "vocabulary_id": "",
        "concept_name": "",
        "source_concept_id": "0",
    }


def _require_concept(store, concept_id: int, domain_id: str, expected_name: str | None = None):
    if store.concept(concept_id) is None:
        store.index_concept_ids({concept_id})
    concept = store.concept(concept_id)
    if concept is None:
        raise RuntimeError(f"Concept {concept_id} is not in CONCEPT.csv.")
    if not concept.is_standard() or concept.domain_id != domain_id:
        raise RuntimeError(
            f"Concept {concept_id} ({concept.concept_name}) is not a current standard {domain_id} concept."
        )
    if expected_name is not None and concept.concept_name != expected_name:
        raise RuntimeError(
            f"Concept {concept_id} is named {concept.concept_name!r}, not {expected_name!r}."
        )
    return concept


def _unique_standard_ucum(store, concept_code: str):
    found = {}
    for concept in store.concepts_by_code("UCUM", concept_code):
        if concept.is_standard() and concept.domain_id == "Unit":
            found[concept.concept_id] = concept
    if len(found) != 1:
        return None
    return next(iter(found.values()))


def _group_codes(rows: list[dict], hospital: str) -> dict:
    grouped = {}
    for row in rows:
        if row["hospital"] != hospital:
            continue
        bucket = grouped.setdefault(row["code"], {"descriptions": [], "units": [], "count": 0})
        bucket["count"] += 1
        if row["description"] and row["description"] not in bucket["descriptions"]:
            bucket["descriptions"].append(row["description"])
        if row["unit"] and row["unit"] not in bucket["units"]:
            bucket["units"].append(row["unit"])
    return grouped


def _mapping_row(hospital: str, code: str, description: str, meaning: str, units: str, decision: str, status: str, evidence: str, limitations: str, target: dict) -> dict:
    return {
        "hospital": hospital,
        "local_code": code,
        "original_description": description,
        "clinical_meaning": meaning,
        "original_units": units,
        "standard_concept_id": target["standard_concept_id"],
        "target_concept_code": target["target_concept_code"],
        "vocabulary_id": target["vocabulary_id"],
        "concept_name": target["concept_name"],
        "mapping_evidence": evidence,
        "mapping_limitations": limitations,
        "mapping_decision": decision,
        "review_status": status,
        "source_concept_id": target["source_concept_id"],
        "athena_release": ATHENA_RELEASE,
        "evaluation_date": EVALUATION_DATE,
    }


def write_mapping_dictionaries() -> None:
    """Write the two explicit dictionaries after checking every target in Athena."""
    self_check_measurement()
    rows = read_lab_rows()
    if len(rows) != EXPECTED_SOURCE_ROWS:
        raise RuntimeError(f"Expected {EXPECTED_SOURCE_ROWS} laboratory rows, found {len(rows)}.")
    print("Opening the vocabulary index for the mapping dictionaries", flush=True)
    store = open_lab_index(rows)
    store.index_concept_ids(
        {item["concept_id"] for item in MANUAL_MAPPINGS}
        | {concept_id for _code, concept_id in APPROVED_UNIT_EQUIVALENCES.values()}
    )
    manual = {item["code"]: item for item in MANUAL_MAPPINGS}
    review = pd.read_csv(H1_REVIEW_PATH, dtype=str, keep_default_na=False)
    review_by_code = {row.local_code: row for row in review.itertuples(index=False)}
    if len(review_by_code) != 119:
        raise RuntimeError(f"Expected 119 Hospital 1 review codes, found {len(review_by_code)}.")
    probable = {code for code, row in review_by_code.items() if row.proposed_decision == "probable_mapping_requires_review"}
    accounted = set(manual) | set(EXCLUDED_PROBABLE)
    missing_review = sorted(probable - accounted)
    if missing_review:
        raise RuntimeError(f"Probable Hospital 1 codes were not reviewed individually: {missing_review}")
    extra_excluded = sorted(set(EXCLUDED_PROBABLE) - probable)
    if extra_excluded:
        raise RuntimeError(f"Excluded codes are not probable proposals: {extra_excluded}")

    test_rows = []
    hospital_1 = _group_codes(rows, "Hospital 1")
    if set(hospital_1) != set(review_by_code):
        raise RuntimeError("Hospital 1 source codes and the review file do not match.")
    for code in sorted(hospital_1):
        group = hospital_1[code]
        observed_units = tuple(group["units"])
        description = _join(group["descriptions"])
        if code in manual:
            item = manual[code]
            if tuple(sorted(observed_units)) != tuple(sorted(item["units"])):
                raise RuntimeError(f"{code} units {observed_units} do not match the reviewed units {item['units']}.")
            concept = _require_concept(store, item["concept_id"], "Measurement", item["name"])
            target = {
                "standard_concept_id": str(concept.concept_id),
                "target_concept_code": concept.concept_code,
                "vocabulary_id": concept.vocabulary_id,
                "concept_name": concept.concept_name,
                "source_concept_id": "0",
            }
            if item["status"] != _APPROVED or item["decision"] not in {"equivalent_mapping", "broader_mapping"}:
                raise RuntimeError(f"{code} is not a closed mapping. Pending decisions are not written.")
            decision = item["decision"]
            status = item["status"]
            evidence = item["evidence"]
            limitations = item["limitations"]
            meaning = item["meaning"]
        else:
            reviewed = review_by_code[code]
            target = _blank_target()
            decision = "unmapped"
            status = "not_mapped"
            meaning = reviewed.clinical_meaning
            if code in EXCLUDED_PROBABLE:
                limitations = EXCLUDED_PROBABLE[code]
                evidence = "The code was reviewed individually and was not given a standard concept."
            elif reviewed.proposed_decision == "ambiguous_mapping":
                evidence = "More than one candidate remains."
                limitations = "No candidate was selected. A preferred word ending is not a reason to choose."
            elif reviewed.proposed_decision == "insufficient_information":
                evidence = "The source does not identify one general measurement concept."
                limitations = "No concept limited to the stated analyte was verified, so none was selected."
            else:
                raise RuntimeError(f"{code} has decision {reviewed.proposed_decision} and is not in the manual list.")
            if reviewed.candidate_concept_id:
                limitations = f"{limitations} Not used: {reviewed.candidate_concept_name} ({reviewed.candidate_concept_id})."
        test_rows.append(_mapping_row("Hospital 1", code, description, meaning, _join(group["units"]), decision, status, evidence, limitations, target))

    hospital_2 = _group_codes(rows, "Hospital 2")
    if len(hospital_2) != 97:
        raise RuntimeError(f"Expected 97 Hospital 2 LOINC codes, found {len(hospital_2)}.")
    for code in sorted(hospital_2):
        analysis = analyze_code(store, "LOINC", code, "Measurement")
        verified = [concept for concept in analysis["verified"] if concept.domain_id == "Measurement"]
        if analysis["disposition"] != "SINGLE_MEASUREMENT_TARGET" or len(verified) != 1:
            raise RuntimeError(f"LOINC {code} is not one current standard Measurement target.")
        if analysis["source_selection"]["status"] != "selected":
            raise RuntimeError(f"LOINC {code} has no single source concept.")
        target_concept = verified[0]
        source_id = analysis["source_selection"]["selected_id"]
        source = store.concept(source_id)
        if source is None or source.vocabulary_id != "LOINC" or source.concept_code != code:
            raise RuntimeError(f"LOINC {code} source concept {source_id} does not match the code.")
        group = hospital_2[code]
        target = {
            "standard_concept_id": str(target_concept.concept_id),
            "target_concept_code": target_concept.concept_code,
            "vocabulary_id": target_concept.vocabulary_id,
            "concept_name": target_concept.concept_name,
            "source_concept_id": str(source.concept_id),
        }
        test_rows.append(
            _mapping_row(
                "Hospital 2",
                code,
                _join(group["descriptions"]),
                target_concept.concept_name,
                _join(group["units"]),
                "official_loinc",
                "approved",
                "The LOINC code has one current standard Measurement target in Athena. The description was not used to choose it.",
                "A manual name search was not used. The source description stays in the lineage.",
                target,
            )
        )

    hospital_3 = _group_codes(rows, "Hospital 3")
    for code in sorted(hospital_3):
        group = hospital_3[code]
        test_rows.append(
            _mapping_row(
                "Hospital 3",
                code,
                "",
                "Unknown. Hospital 3 has no analyte description.",
                _join(group["units"]),
                "unmapped",
                "not_mapped",
                "A shared local code, a unit, or a numeric distribution is not a crosswalk.",
                "Hospital 3 stays at measurement_concept_id 0 until a source description or another vocabulary identifies the test.",
                _blank_target(),
            )
        )
    if len(hospital_3) != 142:
        raise RuntimeError("Hospital 3 does not have 142 local codes.")

    unit_rows = []
    observed = sorted({row["unit"] for row in rows if row["unit"]}, key=lambda text: text.casefold())
    exact_rows = 0
    notation_rows = 0
    unmapped_rows = 0
    for unit in observed:
        count = sum(1 for row in rows if row["unit"] == unit)
        if unit in UNMAPPED_UNITS:
            concept = None
        elif unit in APPROVED_UNIT_EQUIVALENCES:
            standard_code, expected_id = APPROVED_UNIT_EQUIVALENCES[unit]
            concept = _unique_standard_ucum(store, standard_code)
            if concept is None or concept.concept_id != expected_id:
                found = None if concept is None else concept.concept_id
                raise RuntimeError(f"{unit} did not resolve to UCUM {standard_code} concept {expected_id}. Found {found}.")
        else:
            concept = _unique_standard_ucum(store, unit)
        if unit in UNMAPPED_UNITS or concept is None:
            if unit not in UNMAPPED_UNITS and concept is None:
                raise RuntimeError(f"Unit {unit!r} is neither an approved UCUM concept nor an explicit unmapped unit.")
            unit_rows.append({
                "source_unit": unit,
                "standard_ucum": "",
                "unit_concept_id": "0",
                "concept_name": "",
                "mapping_decision": "unmapped",
                "conversion_factor": "",
                "unit_source_concept_policy": "zero",
                "mapping_evidence": "No approved current standard UCUM concept is used for this text.",
                "mapping_limitations": "The original text is preserved. The numeric result is not converted.",
                "athena_release": ATHENA_RELEASE,
                "evaluation_date": EVALUATION_DATE,
            })
            unmapped_rows += count
            continue
        notation = unit in APPROVED_UNIT_EQUIVALENCES
        unit_rows.append({
            "source_unit": unit,
            "standard_ucum": concept.concept_code,
            "unit_concept_id": str(concept.concept_id),
            "concept_name": concept.concept_name,
            "mapping_decision": "approved_notation" if notation else "exact_ucum",
            "conversion_factor": "1",
            "unit_source_concept_policy": "zero" if notation else "same_as_standard",
            "mapping_evidence": (
                "Notation or case differs and the magnitude is unchanged."
                if notation
                else "The source text is the current standard UCUM concept_code."
            ),
            "mapping_limitations": "The numeric result and the reference range are not converted.",
            "athena_release": ATHENA_RELEASE,
            "evaluation_date": EVALUATION_DATE,
        })
        if notation:
            notation_rows += count
        else:
            exact_rows += count
    missing_rows = sum(1 for row in rows if row["unit"] == "")
    unit_rows.append({
        "source_unit": "",
        "standard_ucum": "",
        "unit_concept_id": "",
        "concept_name": "",
        "mapping_decision": "missing",
        "conversion_factor": "",
        "unit_source_concept_policy": "null",
        "mapping_evidence": "The source unit cell is empty.",
        "mapping_limitations": "Both unit concept fields stay empty. No unit is invented.",
        "athena_release": ATHENA_RELEASE,
        "evaluation_date": EVALUATION_DATE,
    })
    counts = {
        "exact": exact_rows,
        "notation": notation_rows,
        "unmapped": unmapped_rows,
        "missing": missing_rows,
    }
    expected = {
        "exact": EXPECTED_EXACT_UNIT_ROWS,
        "notation": EXPECTED_NOTATION_UNIT_ROWS,
        "unmapped": EXPECTED_UNMAPPED_UNIT_ROWS,
        "missing": EXPECTED_MISSING_UNIT_ROWS,
    }
    if counts != expected:
        raise RuntimeError(f"Unit row counts {counts} differ from the reviewed counts {expected}.")
    if exact_rows + notation_rows + unmapped_rows + missing_rows != EXPECTED_SOURCE_ROWS:
        raise RuntimeError("Unit decisions do not cover every laboratory row.")

    MAPPING_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(test_rows, columns=TEST_MAPPING_COLUMNS).to_csv(TEST_MAPPING_PATH, index=False)
    pd.DataFrame(unit_rows, columns=UNIT_MAPPING_COLUMNS).to_csv(UNIT_MAPPING_PATH, index=False)
    mapped_h1 = sum(hospital_1[code]["count"] for code in hospital_1 if code in manual)
    print(f"Test mappings: {len(test_rows)}. Hospital 1 mapped rows: {mapped_h1}.", flush=True)
    print(f"Unit rows exact {exact_rows}, notation {notation_rows}, unmapped {unmapped_rows}, missing {missing_rows}.", flush=True)
    print(f"Wrote {TEST_MAPPING_PATH.name} and {UNIT_MAPPING_PATH.name}.", flush=True)


def load_test_mapping() -> dict:
    frame = pd.read_csv(TEST_MAPPING_PATH, dtype=str, keep_default_na=False)
    if list(frame.columns) != TEST_MAPPING_COLUMNS:
        raise RuntimeError("laboratory_test_mapping.csv does not have the expected columns.")
    mapping = {}
    for row in frame.to_dict(orient="records"):
        key = (row["hospital"], row["local_code"])
        if key in mapping:
            raise RuntimeError(f"Duplicate mapping for {key}.")
        mapping[key] = row
    return mapping


def load_conversion_rules() -> dict:
    """Return rules keyed by hospital, source code, measurement concept, unit text, and unit concept."""
    frame = pd.read_csv(CONVERSION_PATH, dtype=str, keep_default_na=False)
    if list(frame.columns) != CONVERSION_COLUMNS:
        raise RuntimeError("laboratory_unit_conversion.csv does not have the expected columns.")
    rules = {}
    seen_ids = set()
    for row in frame.to_dict(orient="records"):
        if row["rule_id"] in seen_ids:
            raise RuntimeError(f"Duplicate conversion rule {row['rule_id']}.")
        seen_ids.add(row["rule_id"])
        Decimal(row["conversion_factor"])
        Decimal(row["conversion_offset"])
        int(row["expected_affected_rows"])
        key = (
            row["hospital"],
            row["source_code"],
            row["measurement_concept_id"],
            row["original_unit"],
            row["original_unit_concept_id"],
        )
        if key in rules:
            raise RuntimeError(f"Two conversion rules match {key}.")
        rules[key] = row
    if set(seen_ids) != {"hematocrit_ll_to_percent", "mchc_gl_to_gdl"}:
        raise RuntimeError(f"The conversion dictionary is not the two approved rules: {sorted(seen_ids)}.")
    return rules


def convert_number(original: str, factor: str, offset: str) -> str:
    """Apply one conversion to the original number. The result is an exact decimal string."""
    value = Decimal(original) * Decimal(factor) + Decimal(offset)
    return format(value, "f")


def convert_limits(low: str, high: str, factor: str, offset: str) -> tuple[str, str]:
    """Apply the same factor to both finite limits. Empty limits stay empty."""
    if low == "" and high == "":
        return "", ""
    if low == "" or high == "":
        raise RuntimeError("A converted reference range must have both limits.")
    converted_low = convert_number(low, factor, offset)
    converted_high = convert_number(high, factor, offset)
    if Decimal(converted_low) > Decimal(converted_high):
        raise RuntimeError("Converted reference limits are out of order.")
    return converted_low, converted_high


def conversion_defects(
    original_value: str,
    stored_value: str,
    source_value: str,
    measurement_concept_id: str,
    stored_unit_concept_id: str,
    rule: dict | None,
) -> list[str]:
    """Name the ways a converted row can be wrong. An empty list is a valid row."""
    defects = []
    if source_value == "" or source_value != original_value:
        defects.append("lost_source_value")
    if rule is None:
        if stored_value != original_value:
            defects.append("unintended_conversion")
        return defects
    if str(measurement_concept_id) != rule["measurement_concept_id"]:
        defects.append("unrelated_concept")
    expected = convert_number(original_value, rule["conversion_factor"], rule["conversion_offset"])
    applied_twice = convert_number(expected, rule["conversion_factor"], rule["conversion_offset"])
    if stored_value == applied_twice and Decimal(applied_twice) != Decimal(expected):
        defects.append("applied_twice")
    elif stored_value != expected:
        if stored_value == original_value and stored_unit_concept_id == rule["target_unit_concept_id"]:
            defects.append("unit_without_value")
        else:
            defects.append("incorrect_factor")
    if stored_unit_concept_id != rule["target_unit_concept_id"]:
        defects.append("unit_not_normalized")
    return defects


def _self_check_unit_conversion() -> None:
    """Reject a unit-only change, a wrong factor, a second pass, another concept, or a lost source value."""
    rule = {
        "measurement_concept_id": "3009542",
        "target_unit_concept_id": "8554",
        "conversion_factor": "100",
        "conversion_offset": "0",
    }
    if conversion_defects("0.40", "40.00", "0.40", "3009542", "8554", rule):
        raise RuntimeError("The approved hematocrit conversion was rejected.")
    if "unit_without_value" not in conversion_defects("0.40", "0.40", "0.40", "3009542", "8554", rule):
        raise RuntimeError("Changing only the unit was accepted.")
    if "incorrect_factor" not in conversion_defects("0.40", "4.00", "0.40", "3009542", "8554", rule):
        raise RuntimeError("An incorrect conversion factor was accepted.")
    if "applied_twice" not in conversion_defects("0.40", "4000.00", "0.40", "3009542", "8554", rule):
        raise RuntimeError("Applying the conversion twice was accepted.")
    if "unrelated_concept" not in conversion_defects("0.40", "40.00", "0.40", "3001604", "8554", rule):
        raise RuntimeError("The hematocrit conversion was accepted for another measurement concept.")
    if "lost_source_value" not in conversion_defects("0.40", "40.00", "", "3009542", "8554", rule):
        raise RuntimeError("A missing original source value was accepted.")
    if "unintended_conversion" not in conversion_defects("12.5", "125", "12.5", "1", "8554", None):
        raise RuntimeError("A conversion without an approved rule was accepted.")
    if convert_number("328", "0.1", "0") != "32.8":
        raise RuntimeError("The MCHC conversion did not produce 32.8.")
    if convert_limits("284", "358", "0.1", "0") != ("28.4", "35.8"):
        raise RuntimeError("The same factor was not applied to both reference limits.")
    twice = convert_number(convert_number("0.40", "100", "0"), "100", "0")
    if twice == convert_number("0.40", "100", "0"):
        raise RuntimeError("A second conversion could not be distinguished from the first.")


def load_unit_mapping() -> dict:
    frame = pd.read_csv(UNIT_MAPPING_PATH, dtype=str, keep_default_na=False)
    if list(frame.columns) != UNIT_MAPPING_COLUMNS:
        raise RuntimeError("laboratory_unit_mapping.csv does not have the expected columns.")
    mapping = {}
    for row in frame.to_dict(orient="records"):
        if row["source_unit"] in mapping:
            raise RuntimeError(f"Duplicate unit mapping for {row['source_unit']!r}.")
        mapping[row["source_unit"]] = row
    return mapping


def _duplicate_keys(rows: list[dict]) -> set[tuple]:
    groups = defaultdict(list)
    for row in rows:
        key = (
            row["hospital"],
            row["person_id"],
            row["episode_id"],
            row["code"],
            row["description"],
            row["date_text"],
            row["time_text"],
            row["result"],
            row["unit"],
            row["request_id"],
            row["range_text"],
            row["flag_text"],
        )
        groups[key].append(row["source_row"])
    duplicated = set()
    for key, source_rows in groups.items():
        if len(source_rows) > 1:
            for source_row in source_rows:
                duplicated.add((key[0], source_row))
    return duplicated


def _issue(issue_type: str, category: str, row: dict, description: str) -> dict:
    event = row["date_text"]
    if row["time_text"]:
        event = f"{event} {row['time_text']}"
    return {
        "severity": "WARNING",
        "issue_category": category,
        "issue_type": issue_type,
        "hospital": row["hospital"],
        "person_id": row["person_id"],
        "visit_occurrence_id": row["episode_id"],
        "source_table": row["source_file"],
        "source_row": row["source_row"],
        "event_datetime": event,
        "description": description,
    }


def _nullable_int(text: str):
    if text == "":
        return pd.NA
    return int(text)


def build_measurement(store=None) -> tuple[pd.DataFrame, pd.DataFrame, list[dict], dict]:
    """Return MEASUREMENT, its lineage, quality warnings, and summary counts."""
    self_check_measurement()
    rows = read_lab_rows()
    test_map = load_test_mapping()
    unit_map = load_unit_mapping()
    conversion_rules = load_conversion_rules()
    if store is None:
        store = open_lab_index(rows)
    _verify_dictionary_targets(store, test_map, unit_map)
    _verify_conversion_rules(store, conversion_rules)
    duplicated = _duplicate_keys(rows)
    deaths = load_death_index()
    prepared = []
    issues = []
    for row in rows:
        context = f"{row['hospital']} ({row['source_file']}, row {row['source_row']})"
        if not row["date_text"]:
            raise ValueError(f"{context}: laboratory date is missing. No date was invented.")
        clock = ""
        if row["time_text"]:
            clock = parse_clock_time(row["time_text"], context)
        if not (RESULT_INTEGER.fullmatch(row["result"]) or RESULT_DECIMAL_POINT.fullmatch(row["result"])):
            raise ValueError(f"{context}: result {row['result']!r} is not a plain integer or decimal. It was not changed.")
        Decimal(row["result"])
        test = test_map.get((row["hospital"], row["code"]))
        if test is None:
            raise ValueError(f"{context}: code {row['code']!r} is not in the laboratory test dictionary.")
        if test["review_status"] == _PENDING or test["athena_release"] != ATHENA_RELEASE or test["evaluation_date"] != EVALUATION_DATE:
            raise ValueError(f"{context}: the dictionary row is not an approved final mapping.")
        if test["mapping_decision"] not in APPROVED_DECISIONS | {"unmapped"}:
            raise ValueError(f"{context}: mapping decision {test['mapping_decision']!r} is not final.")
        concept_text = test["standard_concept_id"]
        if test["mapping_decision"] == "unmapped" and concept_text not in {"", "0"}:
            raise ValueError(f"{context}: an unmapped code has a standard concept.")
        if test["mapping_decision"] in APPROVED_DECISIONS and (concept_text in {"", "0"} or test["review_status"] != _APPROVED):
            raise ValueError(f"{context}: a mapped code is not approved.")
        unit = unit_map.get(row["unit"])
        if unit is None:
            raise ValueError(f"{context}: unit {row['unit']!r} is not in the unit dictionary.")
        low, high, range_status = parse_reference(row["range_text"])
        if range_status in {"invalid_order", "unparsed"}:
            issues.append(_issue(
                "MEASUREMENT_REFERENCE_RANGE_INVALID",
                "SOURCE",
                row,
                "The reference range is not an ordered pair of finite numbers. The limits were left empty.",
            ))
        if range_status == "ok" and row["flag_text"] == "" and Decimal(row["result"]) > Decimal(high):
            issues.append(_issue(
                "MEASUREMENT_FLAG_RANGE_MISMATCH",
                "SOURCE",
                row,
                "The result is above the reference range and Normalidad is empty. This is a possible source inconsistency, not a confirmed clinical error.",
            ))
        if (row["hospital"], row["source_row"]) in duplicated:
            issues.append(_issue(
                "MEASUREMENT_EXACT_DUPLICATE",
                "SOURCE",
                row,
                "Another laboratory row has the same patient, episode, code, time, result, and unit. The row is kept.",
            ))
        if test["mapping_decision"] == "unmapped":
            issues.append(_issue(
                "MEASUREMENT_UNMAPPED",
                "MAPPING",
                row,
                "No approved standard Measurement concept. measurement_concept_id is 0.",
            ))
        if unit["mapping_decision"] == "missing":
            issues.append(_issue(
                "MEASUREMENT_UNIT_MISSING",
                "SOURCE",
                row,
                "The source unit is empty. No unit concept was invented.",
            ))
        elif unit["mapping_decision"] == "unmapped":
            issues.append(_issue(
                "MEASUREMENT_UNIT_UNMAPPED",
                "MAPPING",
                row,
                f"Unit {row['unit']} has no approved UCUM concept. The original text is kept and the number is not converted.",
            ))
        prepared.append({
            "row": row,
            "clock": clock,
            "test": test,
            "unit": unit,
            "low": low,
            "high": high,
            "duplicate": "yes" if (row["hospital"], row["source_row"]) in duplicated else "no",
        })

    prepared.sort(key=lambda item: (
        HOSPITAL_ORDER[item["row"]["hospital"]],
        item["row"]["source_row"],
        int(item["test"]["standard_concept_id"]),
    ))
    outputs = []
    lineage = []
    for measurement_id, item in enumerate(prepared, start=1):
        row = item["row"]
        test = item["test"]
        unit = item["unit"]
        rule = conversion_rules.get((
            row["hospital"],
            row["code"],
            test["standard_concept_id"],
            row["unit"],
            unit["unit_concept_id"],
        ))
        value_as_number = row["result"]
        unit_concept_id = _nullable_int(unit["unit_concept_id"])
        range_low = item["low"] or None
        range_high = item["high"] or None
        if rule is not None:
            value_as_number = convert_number(row["result"], rule["conversion_factor"], rule["conversion_offset"])
            if item["low"] or item["high"]:
                range_low, range_high = convert_limits(
                    item["low"], item["high"], rule["conversion_factor"], rule["conversion_offset"]
                )
            unit_concept_id = int(rule["target_unit_concept_id"])
        normalized_unit = "" if unit_concept_id is None or pd.isna(unit_concept_id) else str(int(unit_concept_id))
        outputs.append({
            "hospital": row["hospital"],
            "source_row": row["source_row"],
            "measurement_id": measurement_id,
            "person_id": row["person_id"],
            "measurement_concept_id": int(test["standard_concept_id"]),
            "measurement_date": row["date_text"],
            "measurement_datetime": f"{row['date_text']} {item['clock']}" if item["clock"] else None,
            "measurement_time": None,
            "measurement_type_concept_id": 0,
            "operator_concept_id": None,
            "value_as_number": value_as_number,
            "value_as_concept_id": None,
            "unit_concept_id": unit_concept_id,
            "range_low": range_low,
            "range_high": range_high,
            "provider_id": None,
            "visit_occurrence_id": row["episode_id"],
            "visit_detail_id": None,
            "measurement_source_value": row["code"],
            "measurement_source_concept_id": int(test["source_concept_id"]),
            "unit_source_value": row["unit"] or None,
            "unit_source_concept_id": _source_unit_concept(unit),
            "value_source_value": row["result"],
            "measurement_event_id": None,
            "meas_event_field_concept_id": None,
        })
        lineage.append({
            "hospital": row["hospital"],
            "source_file": row["source_file"],
            "source_row": row["source_row"],
            "measurement_id": measurement_id,
            "person_id": row["person_id"],
            "episode_id": row["episode_id"],
            "request_id": row["request_id"],
            "laboratory_code": row["code"],
            "description": row["description"],
            "measurement_date": row["date_text"],
            "measurement_time": item["clock"],
            "result": row["result"],
            "unit": row["unit"],
            "reference_range": row["range_text"],
            "abnormality_flag": row["flag_text"],
            "source_concept_id": int(test["source_concept_id"]),
            "standard_concept_id": int(test["standard_concept_id"]),
            "mapping_method": test["mapping_decision"],
            "mapping_status": test["review_status"],
            "unit_mapping_method": unit["mapping_decision"],
            "unit_mapping_status": unit["mapping_decision"],
            "mapping_evidence": test["mapping_evidence"],
            "mapping_limitations": test["mapping_limitations"],
            "possible_duplicate": item["duplicate"],
            "original_numeric_value": row["result"],
            "original_unit_concept_id": unit["unit_concept_id"],
            "normalized_numeric_value": value_as_number,
            "normalized_unit_concept_id": normalized_unit,
            "conversion_rule": "" if rule is None else rule["rule_id"],
            "conversion_factor": "" if rule is None else rule["conversion_factor"],
            "conversion_offset": "" if rule is None else rule["conversion_offset"],
            "conversion_applied": "no" if rule is None else "yes",
        })
    _require_expected_conversions(lineage, conversion_rules)
    stats = _summary(rows, outputs, lineage, issues, deaths)
    return _measurement_frame(outputs), _lineage_frame(lineage), issues, stats


def _source_unit_concept(unit: dict):
    policy = unit["unit_source_concept_policy"]
    if policy == "null":
        return pd.NA
    if policy == "zero":
        return 0
    if policy == "same_as_standard":
        return int(unit["unit_concept_id"])
    raise RuntimeError(f"Unknown unit source policy {policy}.")


def _summary(rows, outputs, lineage, issues, deaths) -> dict:
    by_hospital = Counter(row["hospital"] for row in outputs)
    mapped = Counter(row["hospital"] for row in outputs if int(row["measurement_concept_id"]) != 0)
    unmapped = Counter(row["hospital"] for row in outputs if int(row["measurement_concept_id"]) == 0)
    manual_methods = {"equivalent_mapping", "broader_mapping"}
    manual = Counter(row["hospital"] for row in lineage if row["mapping_method"] in manual_methods)
    equivalent = Counter(row["hospital"] for row in lineage if row["mapping_method"] == "equivalent_mapping")
    broader = Counter(row["hospital"] for row in lineage if row["mapping_method"] == "broader_mapping")
    issue_counts = Counter(item["issue_type"] for item in issues)
    after_death = 0
    for row in rows:
        death = deaths.get(row["person_id"])
        if death is None:
            continue
        event = {
            "event_date": pd.to_datetime(row["date_text"]).date(),
            "event_time": row["time_text"],
            "date_text": row["date_text"],
        }
        if _event_after_death(event, death):
            after_death += 1
    return {
        "rows": len(outputs),
        "by_hospital": dict(by_hospital),
        "mapped_by_hospital": dict(mapped),
        "unmapped_by_hospital": dict(unmapped),
        "manual_by_hospital": dict(manual),
        "mapped_rows": sum(mapped.values()),
        "unmapped_rows": sum(unmapped.values()),
        "manual_rows": sum(manual.values()),
        "manual_codes": len({row["laboratory_code"] for row in lineage if row["mapping_method"] in manual_methods}),
        "equivalent_rows": sum(equivalent.values()),
        "broader_rows": sum(broader.values()),
        "ranges": sum(1 for row in outputs if row["range_low"] is not None),
        "missing_units": issue_counts["MEASUREMENT_UNIT_MISSING"],
        "unmapped_units": issue_counts["MEASUREMENT_UNIT_UNMAPPED"],
        "duplicate_rows": issue_counts["MEASUREMENT_EXACT_DUPLICATE"],
        "flag_mismatches": issue_counts["MEASUREMENT_FLAG_RANGE_MISMATCH"],
        "invalid_ranges": issue_counts["MEASUREMENT_REFERENCE_RANGE_INVALID"],
        "after_death": after_death,
        "issue_counts": dict(issue_counts),
    }


def _measurement_frame(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    for column in [
        "measurement_id",
        "person_id",
        "measurement_concept_id",
        "measurement_type_concept_id",
        "visit_occurrence_id",
        "measurement_source_concept_id",
    ]:
        frame[column] = frame[column].astype("Int64")
    for column in ["operator_concept_id", "value_as_concept_id", "unit_concept_id", "provider_id", "visit_detail_id", "unit_source_concept_id", "measurement_event_id", "meas_event_field_concept_id"]:
        frame[column] = frame[column].astype("Int64")
    for column in ["measurement_date", "measurement_datetime", "measurement_time", "value_as_number", "range_low", "range_high", "measurement_source_value", "unit_source_value", "value_source_value"]:
        frame[column] = frame[column].astype("string")
    return frame[MEASUREMENT_COLUMNS]


def _lineage_frame(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=LINEAGE_COLUMNS)
    for column in ["source_row", "measurement_id", "person_id", "episode_id", "source_concept_id", "standard_concept_id"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Int64")
    for column in LINEAGE_COLUMNS:
        if column not in ["source_row", "measurement_id", "person_id", "episode_id", "source_concept_id", "standard_concept_id"]:
            frame[column] = frame[column].astype("string")
    return frame


def _verify_dictionary_targets(store, test_map: dict, unit_map: dict) -> None:
    concept_ids = set()
    for row in test_map.values():
        if row["standard_concept_id"] not in {"", "0"}:
            concept_ids.add(int(row["standard_concept_id"]))
        if row["source_concept_id"] not in {"", "0"}:
            concept_ids.add(int(row["source_concept_id"]))
    for row in unit_map.values():
        if row["unit_concept_id"] not in {"", "0"}:
            concept_ids.add(int(row["unit_concept_id"]))
    store.index_concept_ids(concept_ids)
    _ensure_loinc_relationships(store, test_map)
    for row in test_map.values():
        if row["standard_concept_id"] in {"", "0"}:
            continue
        concept = _require_concept(store, int(row["standard_concept_id"]), "Measurement", row["concept_name"])
        if concept.concept_code != row["target_concept_code"] or concept.vocabulary_id != row["vocabulary_id"]:
            raise RuntimeError(f"Dictionary target {row['standard_concept_id']} does not match Athena.")
        if row["hospital"] == "Hospital 2":
            source = store.concept(int(row["source_concept_id"]))
            if source is None or source.vocabulary_id != "LOINC" or source.concept_code != row["local_code"]:
                raise RuntimeError(f"LOINC source concept for {row['local_code']} does not match Athena.")
            if not _loinc_target_agrees(store, source, concept):
                raise RuntimeError(f"LOINC {row['local_code']} does not agree with its dictionary target.")
    for row in unit_map.values():
        if row["mapping_decision"] == "missing":
            continue
        if row["mapping_decision"] == "unmapped":
            if row["unit_concept_id"] != "0":
                raise RuntimeError(f"Unmapped unit {row['source_unit']} has a concept id.")
            continue
        concept = _require_concept(store, int(row["unit_concept_id"]), "Unit", row["concept_name"])
        if concept.concept_code != row["standard_ucum"]:
            raise RuntimeError(f"Unit {row['source_unit']} does not match UCUM {concept.concept_code}.")
        if concept.vocabulary_id != "UCUM":
            raise RuntimeError(f"Unit concept {concept.concept_id} is not UCUM.")
        if row["conversion_factor"] != "1":
            raise RuntimeError(f"Unit {row['source_unit']} would change the magnitude.")


def _verify_conversion_rules(store, rules: dict) -> None:
    """Confirm both approved rules against the loaded Athena concepts."""
    expected = {
        "hematocrit_ll_to_percent": {
            "measurement_name": "Hematocrit [Volume Fraction] of Blood by calculation",
            "original_name": "liter per liter",
            "target_name": "percent",
        },
        "mchc_gl_to_gdl": {
            "measurement_name": "MCHC [Entitic Mass/volume] in Red Blood Cells",
            "original_name": "gram per liter",
            "target_name": "gram per deciliter",
        },
    }
    for rule in rules.values():
        names = expected[rule["rule_id"]]
        measurement = _require_concept(
            store, int(rule["measurement_concept_id"]), "Measurement", names["measurement_name"]
        )
        if measurement.vocabulary_id != rule["source_vocabulary"] or measurement.concept_code != rule["source_code"]:
            raise RuntimeError(f"{rule['rule_id']} does not match the Athena measurement concept.")
        original = _require_concept(
            store, int(rule["original_unit_concept_id"]), "Unit", names["original_name"]
        )
        target = _require_concept(
            store, int(rule["target_unit_concept_id"]), "Unit", names["target_name"]
        )
        if original.vocabulary_id != "UCUM" or original.concept_code != rule["original_unit"]:
            raise RuntimeError(f"{rule['rule_id']} original unit does not match Athena.")
        if target.vocabulary_id != "UCUM" or target.concept_code != rule["target_unit"]:
            raise RuntimeError(f"{rule['rule_id']} target unit does not match Athena.")


def _require_expected_conversions(lineage: list[dict], rules: dict) -> None:
    counts = Counter(row["conversion_rule"] for row in lineage if row["conversion_applied"] == "yes")
    for rule in rules.values():
        found = counts.get(rule["rule_id"], 0)
        expected = int(rule["expected_affected_rows"])
        if found != expected:
            raise RuntimeError(f"{rule['rule_id']} converted {found} rows. The approved count is {expected}.")
    if sum(counts.values()) != 174:
        raise RuntimeError(f"Approved conversions changed {sum(counts.values())} rows. The approved total is 174.")


def _ensure_loinc_relationships(store, test_map: dict) -> None:
    needed = set()
    for row in test_map.values():
        if row["hospital"] != "Hospital 2" or row["source_concept_id"] in {"", "0"}:
            continue
        source = store.concept(int(row["source_concept_id"]))
        if source is None:
            continue
        if source.concept_id == int(row["standard_concept_id"]) and source.is_standard() and source.domain_id == "Measurement":
            continue
        if not store.relationships_from(source.concept_id):
            needed.add(source.concept_id)
    if needed:
        store.index_relationships(needed)


def _loinc_target_agrees(store, source, target) -> bool:
    if source.concept_id == target.concept_id and source.is_standard() and source.domain_id == "Measurement":
        return True
    return any(
        item.concept_id_2 == target.concept_id
        for item in store.valid_relationships(source.concept_id, "Maps to")
    )


def validate_measurement(measurement_df, lineage_df, person_df, visit_df, store, stats: dict, check) -> None:
    """Blocking checks compare the output with the source files, Athena, and the dictionaries."""
    check(
        "MEASUREMENT has the 23 official columns",
        list(measurement_df.columns) == MEASUREMENT_COLUMNS,
        ", ".join(measurement_df.columns),
    )
    check(
        "MEASUREMENT primary keys are unique",
        measurement_df["measurement_id"].is_unique and measurement_df["measurement_id"].notna().all(),
        f"rows {len(measurement_df)}",
    )
    def _blank(column):
        return measurement_df[column].isna().any() or (measurement_df[column].astype("string").str.strip() == "").any()

    missing_omop = [column for column in OMOP_REQUIRED_COLUMNS if _blank(column)]
    missing_project = [column for column in PROJECT_REQUIRED_COLUMNS if _blank(column)]
    check("Official OMOP required MEASUREMENT fields are present", not missing_omop, ", ".join(missing_omop) or "ok")
    check("Project-required MEASUREMENT fields are present", not missing_project, ", ".join(missing_project) or "ok")
    source_rows = read_lab_rows()
    test_map = load_test_mapping()
    unit_map = load_unit_mapping()
    conversion_rules = load_conversion_rules()
    _verify_dictionary_targets(store, test_map, unit_map)
    _verify_conversion_rules(store, conversion_rules)
    problems = coverage_problems(
        source_rows,
        lineage_df[["hospital", "source_row"]].to_dict(orient="records"),
    )
    check("Every laboratory source row has one lineage row", not problems, "; ".join(problems) or "ok")
    output_ids = set(measurement_df["measurement_id"].astype(int))
    lineage_ids = set(lineage_df["measurement_id"].astype(int))
    check(
        "Lineage and MEASUREMENT identifiers match in both directions",
        output_ids == lineage_ids and len(measurement_df) == len(lineage_df) == len(source_rows),
        f"output {len(output_ids)}, lineage {len(lineage_ids)}, source {len(source_rows)}",
    )
    person_ids = set(person_df["person_id"].astype(int))
    visit_person = {int(row.visit_occurrence_id): int(row.person_id) for row in visit_df.itertuples(index=False)}
    visit_window = {
        int(row.visit_occurrence_id): (str(row.visit_start_date), str(row.visit_end_date))
        for row in visit_df.itertuples(index=False)
    }
    unknown_person = sorted({int(value) for value in measurement_df["person_id"] if int(value) not in person_ids})
    unknown_visit = sorted({int(value) for value in measurement_df["visit_occurrence_id"] if int(value) not in visit_person})
    check("MEASUREMENT person_id exists in PERSON", not unknown_person, str(unknown_person[:5]) or "ok")
    check("MEASUREMENT visit_occurrence_id exists in VISIT_OCCURRENCE", not unknown_visit, str(unknown_visit[:5]) or "ok")

    by_id = {int(row.measurement_id): row for row in measurement_df.itertuples(index=False)}
    source_by_key = {(row["hospital"], row["source_row"]): row for row in source_rows}
    disagreed = []
    identity_errors = []
    window_errors = []
    lineage_concept_errors = []
    status_errors = []
    null_errors = []
    review_errors = []
    code_errors = []
    result_errors = []
    date_errors = []
    unit_errors = []
    range_errors = []
    concept_errors = []
    invented = []
    for lineage in lineage_df.itertuples(index=False):
        official = by_id.get(int(lineage.measurement_id))
        source = source_by_key.get((str(lineage.hospital), int(lineage.source_row)))
        if official is None or source is None:
            invented.append(int(lineage.measurement_id))
            continue
        if visit_person.get(int(official.visit_occurrence_id)) != int(official.person_id):
            disagreed.append(int(official.measurement_id))
        window = visit_window.get(int(official.visit_occurrence_id))
        identity = _identity_problems(
            official_person=official.person_id,
            official_visit=official.visit_occurrence_id,
            lineage_person=lineage.person_id,
            lineage_episode=lineage.episode_id,
            lineage_file=lineage.source_file,
            source_person=source["person_id"],
            source_episode=source["episode_id"],
            source_file=source["source_file"],
            measurement_date=str(official.measurement_date),
            visit_start=None if window is None else window[0],
            visit_end=None if window is None else window[1],
        )
        if any(name in identity for name in ("person", "episode", "source_file")):
            identity_errors.append(int(official.measurement_id))
        if "visit_window" in identity:
            window_errors.append(int(official.measurement_id))
        if int(lineage.standard_concept_id) != int(official.measurement_concept_id) or int(lineage.source_concept_id) != int(official.measurement_source_concept_id):
            lineage_concept_errors.append(int(official.measurement_id))
        if str(lineage.hospital) != source["hospital"] or int(lineage.source_row) != int(source["source_row"]):
            identity_errors.append(int(official.measurement_id))
        if str(official.measurement_source_value) != source["code"] or str(lineage.laboratory_code) != source["code"]:
            code_errors.append(int(official.measurement_id))
        if str(official.value_source_value) != source["result"] or str(lineage.result) != source["result"] or str(lineage.original_numeric_value) != source["result"]:
            result_errors.append(int(official.measurement_id))
        expected_datetime = f"{source['date_text']} {source['time_text']}" if source["time_text"] else ""
        actual_datetime = "" if pd.isna(official.measurement_datetime) else str(official.measurement_datetime)
        actual_time = "" if pd.isna(official.measurement_time) else str(official.measurement_time)
        if str(official.measurement_date) != source["date_text"] or actual_datetime != expected_datetime or actual_time != "":
            date_errors.append(int(official.measurement_id))
        if str(lineage.measurement_time) != source["time_text"] or str(lineage.description) != source["description"]:
            invented.append(int(official.measurement_id))
        if str(lineage.request_id) != source["request_id"] or str(lineage.reference_range) != source["range_text"] or str(lineage.abnormality_flag) != source["flag_text"]:
            invented.append(int(official.measurement_id))
        actual_unit = "" if pd.isna(official.unit_source_value) else str(official.unit_source_value)
        if actual_unit != source["unit"] or str(lineage.unit) != source["unit"]:
            unit_errors.append(int(official.measurement_id))
        test = test_map[(source["hospital"], source["code"])]
        unit = unit_map[source["unit"]]
        rule = conversion_rules.get((
            source["hospital"],
            source["code"],
            test["standard_concept_id"],
            source["unit"],
            unit["unit_concept_id"],
        ))
        low, high, status = parse_reference(source["range_text"])
        if rule is not None and status == "ok":
            low, high = convert_limits(low, high, rule["conversion_factor"], rule["conversion_offset"])
        actual_low = "" if pd.isna(official.range_low) else str(official.range_low)
        actual_high = "" if pd.isna(official.range_high) else str(official.range_high)
        if actual_low != low or actual_high != high or (status != "ok" and (actual_low or actual_high)):
            range_errors.append(int(official.measurement_id))
        if str(official.measurement_concept_id) != test["standard_concept_id"] or str(official.measurement_source_concept_id) != test["source_concept_id"]:
            concept_errors.append(int(official.measurement_id))
        actual_unit_concept = "" if pd.isna(official.unit_concept_id) else str(int(official.unit_concept_id))
        expected_unit_concept = unit["unit_concept_id"] if rule is None else rule["target_unit_concept_id"]
        expected_source_unit = {"null": "", "zero": "0", "same_as_standard": unit["unit_concept_id"]}[unit["unit_source_concept_policy"]]
        actual_source_unit = "" if pd.isna(official.unit_source_concept_id) else str(int(official.unit_source_concept_id))
        defects = conversion_defects(
            source["result"],
            str(official.value_as_number),
            str(official.value_source_value),
            str(official.measurement_concept_id),
            actual_unit_concept,
            rule,
        )
        if defects or str(lineage.normalized_numeric_value) != str(official.value_as_number):
            result_errors.append(int(official.measurement_id))
        if (
            actual_unit_concept != expected_unit_concept
            or actual_source_unit != expected_source_unit
            or str(lineage.original_unit_concept_id) != unit["unit_concept_id"]
            or str(lineage.normalized_unit_concept_id) != actual_unit_concept
        ):
            unit_errors.append(int(official.measurement_id))
        if rule is None:
            conversion_ok = str(lineage.conversion_applied) == "no" and str(lineage.conversion_rule) == "" and str(lineage.conversion_factor) == "" and str(lineage.conversion_offset) == ""
        else:
            conversion_ok = (
                str(lineage.conversion_applied) == "yes"
                and str(lineage.conversion_rule) == rule["rule_id"]
                and str(lineage.conversion_factor) == rule["conversion_factor"]
                and str(lineage.conversion_offset) == rule["conversion_offset"]
            )
        if not conversion_ok:
            result_errors.append(int(official.measurement_id))
        if int(official.measurement_type_concept_id) != 0:
            invented.append(int(official.measurement_id))
        if any(not pd.isna(getattr(official, column)) for column in NULL_MEASUREMENT_FIELDS):
            null_errors.append(int(official.measurement_id))
        if str(lineage.mapping_method) != test["mapping_decision"] or str(lineage.mapping_status) != test["review_status"]:
            status_errors.append(int(official.measurement_id))
        if test["review_status"] == _PENDING or test["mapping_decision"] not in APPROVED_DECISIONS | {"unmapped"}:
            review_errors.append(int(official.measurement_id))
        if test["mapping_decision"] in APPROVED_DECISIONS and test["review_status"] != _APPROVED:
            review_errors.append(int(official.measurement_id))
        if unit["conversion_factor"] not in {"", "1"}:
            invented.append(int(official.measurement_id))
    check("Measurement person matches the visit person", not disagreed, str(disagreed[:5]) or "ok")
    check(
        "Official person, visit, hospital, source file, and source row match the laboratory row",
        not identity_errors,
        str(identity_errors[:5]) or "ok",
    )
    check("Measurement date falls within the derived visit dates", not window_errors, str(window_errors[:5]) or "ok")
    check("Lineage concept ids match the official MEASUREMENT row", not lineage_concept_errors, str(lineage_concept_errors[:5]) or "ok")
    check("Lineage mapping status matches the final dictionary", not status_errors, str(status_errors[:5]) or "ok")
    check("Optional MEASUREMENT fields that must stay empty are empty", not null_errors, str(null_errors[:5]) or "ok")
    check("Every used mapping has an approved final review status", not review_errors, str(review_errors[:5]) or "ok")
    check("Original laboratory codes are preserved", not code_errors, str(code_errors[:5]) or "ok")
    check("Numeric results match the source or one approved conversion of that source", not result_errors, str(result_errors[:5]) or "ok")
    check("Original laboratory dates and times are preserved", not date_errors, str(date_errors[:5]) or "ok")
    check("Original unit text is preserved and unit concepts follow the approved rule", not unit_errors, str(unit_errors[:5]) or "ok")
    check("Reference range boundaries follow the source text or the same approved factor", not range_errors, str(range_errors[:5]) or "ok")
    converted = lineage_df[lineage_df["conversion_applied"].astype("string") == "yes"]
    hematocrit_rows = int((converted["conversion_rule"].astype("string") == "hematocrit_ll_to_percent").sum())
    mchc_rows = int((converted["conversion_rule"].astype("string") == "mchc_gl_to_gdl").sum())
    check("Exactly 89 hematocrit rows use the approved percent conversion", hematocrit_rows == 89, f"found {hematocrit_rows}")
    check("Exactly 85 MCHC rows use the approved g/dL conversion", mchc_rows == 85, f"found {mchc_rows}")
    check("Exactly 174 measurements are converted", hematocrit_rows + mchc_rows == 174 and len(converted) == 174, f"found {len(converted)}")
    unchanged_rows = int((lineage_df["conversion_applied"].astype("string") == "no").sum())
    check("The other 12044 measurement rows are not converted", unchanged_rows == 12044, f"found {unchanged_rows}")
    preservation_problems = _preserved_measurement_problems(measurement_df)
    check(
        "Identifiers and unconverted values match the pre-normalization MEASUREMENT file",
        not preservation_problems,
        "; ".join(preservation_problems[:5]) or "ok",
    )
    check("Measurement concepts follow the explicit dictionary", not concept_errors, str(concept_errors[:5]) or "ok")
    check("No source description, request, flag, or provenance was invented", not invented, str(invented[:5]) or "ok")

    nonzero_measurement = sorted({
        int(row.measurement_concept_id)
        for row in measurement_df.itertuples(index=False)
        if int(row.measurement_concept_id) != 0
    })
    bad_measurement = [
        concept_id
        for concept_id in nonzero_measurement
        if not _is_current_standard(store, concept_id, "Measurement")
    ]
    nonzero_unit = sorted({
        int(row.unit_concept_id)
        for row in measurement_df.itertuples(index=False)
        if not pd.isna(row.unit_concept_id) and int(row.unit_concept_id) != 0
    })
    bad_unit = [concept_id for concept_id in nonzero_unit if not _is_current_standard(store, concept_id, "Unit")]
    check("Non-zero measurement concepts are current standard Measurement concepts", not bad_measurement, str(bad_measurement[:5]) or "ok")
    check("Non-zero unit concepts are current standard Unit concepts", not bad_unit, str(bad_unit[:5]) or "ok")
    local_hits = []
    for (hospital, code), row in test_map.items():
        if hospital == "Hospital 2":
            continue
        if row["source_concept_id"] != "0" or store.concepts_by_code_any_vocabulary(code):
            local_hits.append(code)
    check("Local laboratory codes keep source concept 0", not local_hits, str(local_hits[:5]) or "ok")
    metadata_errors = [
        f"{hospital} {code}"
        for (hospital, code), row in test_map.items()
        if row["athena_release"] != ATHENA_RELEASE or row["evaluation_date"] != EVALUATION_DATE
    ]
    metadata_errors.extend(
        row["source_unit"] or "<missing unit>"
        for row in unit_map.values()
        if row["athena_release"] != ATHENA_RELEASE or row["evaluation_date"] != EVALUATION_DATE
    )
    package_sha = _sha256_file(find_vocabulary_zip())
    check(
        "Dictionary metadata matches the approved Athena package and evaluation date",
        not metadata_errors and package_sha == VOCABULARY_SHA256,
        ", ".join(metadata_errors[:5]) or package_sha,
    )

    check("Current dataset has 12218 MEASUREMENT rows", stats["rows"] == EXPECTED_SOURCE_ROWS, f"found {stats['rows']}", blocking=False)
    for hospital, expected in EXPECTED_ROWS_BY_HOSPITAL.items():
        check(
            f"Current dataset has {expected} measurements for {hospital}",
            stats["by_hospital"].get(hospital) == expected,
            f"found {stats['by_hospital'].get(hospital)}",
            blocking=False,
        )
    check(
        "Current dataset has 4050 Hospital 2 rows with a standard Measurement concept",
        stats["mapped_by_hospital"].get("Hospital 2") == EXPECTED_H2_MAPPED_ROWS,
        f"found {stats['mapped_by_hospital'].get('Hospital 2')}",
        blocking=False,
    )
    check("Current dataset has 4019 populated reference ranges", stats["ranges"] == EXPECTED_RANGES, f"found {stats['ranges']}", blocking=False)
    check("Current dataset has 370 missing units", stats["missing_units"] == EXPECTED_MISSING_UNIT_ROWS, f"found {stats['missing_units']}", blocking=False)
    check("Current dataset has 12 exact duplicate measurement rows", stats["duplicate_rows"] == EXPECTED_DUPLICATE_ROWS, f"found {stats['duplicate_rows']}", blocking=False)
    duplicate_groups = _count_duplicate_groups(source_rows)
    check("Current dataset has 6 exact duplicate groups", duplicate_groups == EXPECTED_DUPLICATE_GROUPS, f"found {duplicate_groups}", blocking=False)
    check("Current dataset has 1897 measurements after recorded death", stats["after_death"] == EXPECTED_AFTER_DEATH, f"found {stats['after_death']}", blocking=False)
    check(
        "Hospital 1 mapped rows are the rows of the approved dictionary codes",
        stats["manual_by_hospital"].get("Hospital 1", 0) == stats["mapped_by_hospital"].get("Hospital 1", 0),
        f"manual {stats['manual_by_hospital'].get('Hospital 1', 0)}, mapped {stats['mapped_by_hospital'].get('Hospital 1', 0)}",
    )
    check(
        "Hospital 3 has no standard measurement concept",
        stats["mapped_by_hospital"].get("Hospital 3", 0) == 0,
        f"found {stats['mapped_by_hospital'].get('Hospital 3', 0)}",
    )


def _preserved_measurement_problems(measurement_df: pd.DataFrame) -> list[str]:
    """Allow only the 174 approved value and unit changes against the saved file."""
    if not PRESERVED_MEASUREMENT_PATH.is_file():
        return ["pre-normalization MEASUREMENT.csv is missing"]
    previous = pd.read_csv(PRESERVED_MEASUREMENT_PATH, dtype=str, keep_default_na=False)
    current = measurement_df.copy()
    for column in current.columns:
        current[column] = current[column].astype("string").fillna("")
    if list(previous.columns) != MEASUREMENT_COLUMNS or len(previous) != len(current):
        return ["preserved MEASUREMENT shape differs"]
    previous = previous.sort_values("measurement_id", kind="mergesort")
    current = current.sort_values("measurement_id", kind="mergesort")
    rules = {
        ("3009542", "44777604"): ("100", "0", "8554"),
        ("3003338", "8636"): ("0.1", "0", "8713"),
    }
    problems = []
    changed = 0
    for old, new in zip(previous.itertuples(index=False), current.itertuples(index=False), strict=True):
        old_map = old._asdict()
        new_map = new._asdict()
        if old_map["measurement_id"] != new_map["measurement_id"]:
            return ["measurement_id values changed"]
        rule = rules.get((old_map["measurement_concept_id"], old_map["unit_concept_id"]))
        row_changed = False
        for column in MEASUREMENT_COLUMNS:
            if old_map[column] == new_map[column]:
                continue
            row_changed = True
            if column not in {"value_as_number", "unit_concept_id"} or rule is None:
                problems.append(f"{old_map['measurement_id']} {column}")
            elif column == "unit_concept_id" and new_map[column] != rule[2]:
                problems.append(f"{old_map['measurement_id']} unit")
            elif column == "value_as_number" and new_map[column] != convert_number(old_map[column], rule[0], rule[1]):
                problems.append(f"{old_map['measurement_id']} value")
            if len(problems) >= 5:
                return problems
        if rule is not None and row_changed:
            changed += 1
        elif rule is not None:
            problems.append(f"{old_map['measurement_id']} matched a rule but did not change")
    if changed != 174:
        problems.append(f"changed rows {changed}")
    return problems


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_current_standard(store, concept_id: int, domain_id: str) -> bool:
    concept = store.concept(concept_id)
    return concept is not None and concept.is_standard() and concept.domain_id == domain_id and concept.vocabulary_id != ""


def _count_duplicate_groups(rows: list[dict]) -> int:
    groups = defaultdict(int)
    for row in rows:
        key = (
            row["hospital"],
            row["person_id"],
            row["episode_id"],
            row["code"],
            row["description"],
            row["date_text"],
            row["time_text"],
            row["result"],
            row["unit"],
            row["request_id"],
            row["range_text"],
            row["flag_text"],
        )
        groups[key] += 1
    return sum(1 for count in groups.values() if count > 1)


def write_measurement_sttm() -> None:
    """Add the MEASUREMENT sheet. The other sheets stay unchanged."""
    import openpyxl

    workbook = openpyxl.load_workbook(STTM_PATH)
    if "MEASUREMENT" in workbook.sheetnames:
        del workbook["MEASUREMENT"]
    sheet = workbook.create_sheet("MEASUREMENT")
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
            "MEASUREMENT",
            omop_field,
            transformation,
            None if vocabulary == "" else vocabulary,
            None if notes == "" else notes,
        ])

    layouts = [
        {
            "hospital": "Hospital 1",
            "source": "laboratorio_hospital1.csv",
            "person": "NHC",
            "episode": "Episodio",
            "date": "FechaExtraccion",
            "time": "HoraExtraccion",
            "datetime": "",
            "code": "codigo_local_lab",
            "description": "descripcion_local_lab",
            "result": "resultado",
            "unit": "Unidades",
            "range": "rangoMuestra",
            "flag": "Normalidad",
            "request": "idPeticionClinica",
        },
        {
            "hospital": "Hospital 2",
            "source": "laboratorio_hospital2.csv",
            "person": "paciente_id",
            "episode": "episodio_id",
            "date": "",
            "time": "",
            "datetime": "fecha_hora_extraccion",
            "code": "analitica_loinc",
            "description": "text_analitica",
            "result": "valor_laboratorio",
            "unit": "unidad_lab",
            "range": "",
            "flag": "",
            "request": "solicitud_lab_id",
        },
        {
            "hospital": "Hospital 3",
            "source": "laboratorio_hospital3.csv",
            "person": "id_px",
            "episode": "id_epi",
            "date": "fecha_lab",
            "time": "hora_lab",
            "datetime": "",
            "code": "idreflab_local",
            "description": "",
            "result": "res_lab",
            "unit": "uni_lab",
            "range": "",
            "flag": "fuera_de_rango",
            "request": "id_lab",
        },
    ]
    for spec in layouts:
        hospital = spec["hospital"]
        source = spec["source"]
        if spec["datetime"]:
            date_rule = f"Parse the calendar date in {spec['datetime']}."
            datetime_rule = f"When {spec['datetime']} includes a clock time, store that datetime, including 00:00:00. If no clock is present, leave NULL."
            date_field = spec["datetime"]
        else:
            date_rule = f"Parse the calendar date in {spec['date']}."
            datetime_rule = f"When {spec['time']} is present, combine it with {spec['date']}, including a recorded 00:00:00. If the time is missing, leave NULL."
            date_field = spec["date"]
        add(hospital, source, spec["person"], "person_id", f"Use the PERSON person_id from {spec['person']}.")
        add(hospital, source, "", "measurement_id", "After rows are ordered by hospital, source row, and target concept_id, assign consecutive integers starting at 1.", "", "One source row produces one output row.")
        add(hospital, source, spec["code"], "measurement_concept_id", "Use the standard concept in laboratory_test_mapping.csv. Store 0 when that dictionary has no standard target.", "Athena concept verified on each run.", "Hospital 3 local codes stay 0. A name search is not run by the ETL.")
        add(hospital, source, date_field, "measurement_date", date_rule, "", "Rows dated after death are kept.")
        add(hospital, source, spec["datetime"] or f"{spec['date']}; {spec['time']}", "measurement_datetime", datetime_rule, "", "Do not invent 00:00:00.")
        add(hospital, source, "", "measurement_time", "Leave NULL.", "", "A recorded clock stays in measurement_datetime.")
        add(hospital, source, "", "measurement_type_concept_id", "Store 0. The measurement provenance is unknown.", "EHR, claim, and registry are not assigned.", "")
        add(hospital, source, "", "operator_concept_id", "Leave NULL.", "", "Every result is an exact number.")
        if hospital == "Hospital 2":
            add(
                hospital,
                source,
                spec["result"],
                "value_as_number",
                "Store the number in valor_laboratorio. For hematocrit concept 3009542 with original unit L/L, multiply the original number by 100. For MCHC concept 3003338 with original unit g/L, multiply the original number by 0.1. Leave every other number unchanged. Always start from the original source number.",
                "laboratory_unit_conversion.csv",
                "The source number stays in value_source_value. L/L and g/L were valid units. The conversion harmonizes them with the units DQD expects.",
            )
        else:
            add(hospital, source, spec["result"], "value_as_number", f"Store the number in {spec['result']} without changing its magnitude or precision.", "", "Decimal commas, operators, and qualitative results are not present.")
        add(hospital, source, "", "value_as_concept_id", "Leave NULL.", "", "Abnormality flags stay in the lineage.")
        if hospital == "Hospital 2":
            add(
                hospital,
                source,
                spec["unit"],
                "unit_concept_id",
                "Use laboratory_unit_mapping.csv, then apply laboratory_unit_conversion.csv only when the measurement concept and the original unit both match. Hematocrit 3009542 with L/L concept 44777604 becomes percent concept 8554. MCHC 3003338 with g/L concept 8636 becomes g/dL concept 8713.",
                "Current standard UCUM",
                "Do not convert other g/L tests. Keep the original unit text in unit_source_value and the original unit concept in unit_source_concept_id. These rows have no reference range, so range_low and range_high stay empty. A future range on a converted row uses the same factor on both limits.",
            )
        else:
            add(hospital, source, spec["unit"], "unit_concept_id", "Use laboratory_unit_mapping.csv. Store 0 when a unit text has no approved concept. Leave NULL when the unit is missing.", "Current standard UCUM, or one approved notation change with factor 1.", "Do not convert the result or the range.")
        if spec["range"]:
            add(hospital, source, spec["range"], "range_low", "Store the lower number when both limits are finite and the lower does not exceed the upper.", "", "Otherwise leave NULL. Do not invent a range.")
            add(hospital, source, spec["range"], "range_high", "Store the upper number of that same pair.", "", "Keep the original range text in the lineage.")
        else:
            add(hospital, source, "", "range_low", "Leave NULL.", "", "This source has no reference range.")
            add(hospital, source, "", "range_high", "Leave NULL.", "", "This source has no reference range.")
        add(hospital, source, "", "provider_id", "Leave NULL.", "", "")
        add(hospital, source, spec["episode"], "visit_occurrence_id", f"Use the VISIT_OCCURRENCE visit_occurrence_id from {spec['episode']}.")
        add(hospital, source, "", "visit_detail_id", "Leave NULL.", "", "")
        add(hospital, source, spec["code"], "measurement_source_value", f"Copy {spec['code']} verbatim.")
        if hospital == "Hospital 2":
            add(hospital, source, spec["code"], "measurement_source_concept_id", "Store the LOINC concept_id recorded in the test dictionary.", "LOINC", "Do not copy a manual standard target into this field.")
        else:
            add(hospital, source, spec["code"], "measurement_source_concept_id", "Store 0. The local code has no Athena source concept.", "", "A standard target is not copied into this field.")
        add(hospital, source, spec["unit"], "unit_source_value", f"Copy {spec['unit']} verbatim. Leave NULL when it is empty.")
        add(hospital, source, spec["unit"], "unit_source_concept_id", "For an exact UCUM code, store that concept_id. For an approved notation change, store 0. For an unmapped unit, store 0. For a missing unit, leave NULL.", "UCUM", "")
        add(hospital, source, spec["result"], "value_source_value", f"Copy {spec['result']} verbatim.")
        add(hospital, source, "", "measurement_event_id", "Leave NULL.", "", "")
        add(hospital, source, "", "meas_event_field_concept_id", "Leave NULL.", "", "")
        if spec["description"]:
            add(hospital, source, spec["description"], "Not mapped", "Keep the original description in measurement_lineage.csv.", "", "Character repair is not written back to the source or the lineage.")
        if spec["flag"]:
            add(hospital, source, spec["flag"], "Not mapped", f"Keep {spec['flag']} in measurement_lineage.csv.", "", "The flag is not a standard concept.")
        add(hospital, source, spec["request"], "Not mapped", f"Keep {spec['request']} in measurement_lineage.csv.", "", "A request id is not measurement_id.")
        add(hospital, source, "source row", "Not mapped", "Keep the 1-based CSV row number in measurement_lineage.csv.", "", "Exact duplicate rows are kept.")
    for column, width in zip("ABCDEFGH", (16, 32, 28, 24, 34, 88, 72, 72)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    workbook.save(STTM_PATH)


if __name__ == "__main__":
    write_measurement_sttm()
    write_mapping_dictionaries()
