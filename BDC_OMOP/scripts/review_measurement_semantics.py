"""Semantic review of local laboratory codes, units, and reference ranges.

This script does not write MEASUREMENT.csv, does not edit the STTM, and does
not approve a mapping. A candidate is a verified Athena concept proposed for
review. Concept ids come from the vocabulary package, not from this file.
"""

from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

import pandas as pd

from assess_semantics import analyze_code
from explore_measurements import (
    RANGE_PAIR,
    classify_result,
    open_lab_index,
    read_lab_rows,
)
from vocabulary import AS_OF_DATE, _norm_name, _open_tsv, find_vocabulary_zip

EXPLORATION = __import__("pathlib").Path(__file__).resolve().parent.parent / "data" / "exploration"
REPORT = __import__("pathlib").Path(__file__).resolve().parent.parent / "documentation" / "measurement_source_assessment.md"
MARKER = "\n## 9. Revisión semántica previa al STTM\n"

SPECIMEN_WORDS = {
    "blood", "serum", "plasma", "urine", "arterial", "venous", "csf",
    "cerebrospinal", "stool", "capillary", "saliva", "fluid", "pleural",
    "peritoneal", "cord", "donor", "swab", "feces", "faeces",
}
METHOD_WORDS = {
    "automated", "manual", "immunoassay", "electrophoresis", "calculated",
    "estimate", "estimated", "corrected", "photometry", "calculation",
}
WORD_RE = re.compile(r"[a-z0-9]+")
# Names that mention the analyte but are not the measurement itself.
NOISE_SNIPPETS = (
    "detected", "reference", "protocol", "questionnaire", "score", "intake",
    "challenge", "antigen", "hla", "variant", "subtype", "finding",
    "morphology", "migration", "culture", "scintigraphy", "diameter",
    "color index", "observable", "panel", "comment", "interpretation",
    "exchangeable", "clearance",
)
GENERAL_WORDS = {
    "measurement", "count", "level", "test", "of", "the", "total", "determination",
    "concentration", "number", "mean", "volume", "time", "ratio", "activity",
    "percent", "percentage", "in", "by", "and", "or", "with", "without",
    "standard", "actual", "international", "normalized", "partial", "high",
    "sensitivity", "sensitive", "calculated", "estimated", "calculation",
    "estimate", "ionized", "ionised", "conjugated", "direct", "indirect",
    "free", "bound", "mass", "molar", "moles", "substance",
}


def repair_text(text: str) -> str:
    """Repair a UTF-8 string that was stored as Latin-1. Leave valid text unchanged."""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _self_check_repair() -> None:
    if repair_text("LeucÃ²cits") != "Leucòcits":
        raise RuntimeError("Encoding repair did not recover Leucòcits.")
    if repair_text("Leucòcits") != "Leucòcits":
        raise RuntimeError("Encoding repair changed text that was already readable.")


def words_of(name: str) -> set[str]:
    return set(WORD_RE.findall(_norm_name(name)))


def token_in(token: str, name_words: set[str]) -> bool:
    if token in name_words:
        return True
    if len(token) <= 3:
        return False
    return f"{token}s" in name_words or f"{token}es" in name_words


def rule(
    codes: list[str],
    meaning: str,
    phrases: list[str],
    tokens: list[str],
    property_any: list[str] | None = None,
    property_forbidden: list[str] | None = None,
    exclude: list[str] | None = None,
    specimen: list[str] | None = None,
    method: list[str] | None = None,
    also_allowed: list[str] | None = None,
    limitation: str = "",
) -> dict:
    return {
        "codes": set(codes),
        "meaning": meaning,
        "phrases": {_norm_name(phrase) for phrase in phrases},
        "tokens": tuple(tokens),
        "property_any": tuple(property_any or ()),
        "property_forbidden": tuple(property_forbidden or ()),
        "exclude": tuple(exclude or ()),
        "specimen": set(specimen or ()),
        "method": set(method or ()),
        "also_allowed": set(also_allowed or ()),
        "limitation": limitation,
    }


def _cell_rules() -> list[dict]:
    """Absolute and relative counts. The unit, not an assumed specimen, separates them."""
    absolute = {
        "LAB1300": ("Leucocyte count", ["leucòcits", "leukocyte count"], ["leukocyte"], ["differential", "esterase", "urine", "stool", "feces"]),
        "LAB1301": ("Platelet count", ["plaquetes", "platelet count"], ["platelet"], ["aggregation", "function", "distribution", "morphology", "poor", "crit"]),
        "LAB1305": ("Erythrocyte count", ["hematies", "erythrocyte count", "red blood cell count"], ["erythrocyte"], ["sedimentation", "distribution", "hypochromic", "urine", "morphology"]),
        "LAB1307": ("Neutrophil count", ["neutròfils", "neutrophil count"], ["neutrophil"], ["band", "segmented", "hypersegmented", "precursor"]),
        "LAB1309": ("Lymphocyte count", ["limfòcits", "lymphocyte count"], ["lymphocyte"], ["atypical", "variant"]),
        "LAB1311": ("Monocyte count", ["monòcits", "monocyte count"], ["monocyte"], []),
        "LAB1313": ("Eosinophil count", ["eosinòfils", "eosinophil count"], ["eosinophil"], []),
        "LAB1316": ("Basophil count", ["basòfils", "basophil count"], ["basophil"], []),
        "LAB1318": ("Large unstained cell count", ["luc", "large unstained cells", "large unstained cell count"], ["unstained", "large", "cell"], []),
        "LABLIMFAM": ("Lymphocyte count", ["limfòcits", "lymphocyte count"], ["lymphocyte"], ["atypical"]),
        "LABMONOAM": ("Monocyte count", ["monòcits", "monocyte count"], ["monocyte"], []),
        "LABNEUTAM": ("Neutrophil count", ["neutròfils", "neutrophil count"], ["neutrophil"], ["band", "segmented"]),
        "LAB1361": ("Reticulocyte count", ["reticulòcits", "reticulocyte count", "reticulocytes"], ["reticulocyte"], []),
    }
    relative = {
        "LAB1306": ("Neutrophils as a percentage", ["neutròfils", "neutrophils/100 leukocytes"], ["neutrophil"], ["band", "segmented"]),
        "LAB1308": ("Lymphocytes as a percentage", ["limfòcits", "lymphocytes/100 leukocytes"], ["lymphocyte"], ["atypical"]),
        "LAB1310": ("Monocytes as a percentage", ["monòcits", "monocytes/100 leukocytes"], ["monocyte"], []),
        "LAB1312": ("Eosinophils as a percentage", ["eosinòfils", "eosinophils/100 leukocytes"], ["eosinophil"], []),
        "LAB1315": ("Basophils as a percentage", ["basòfils", "basophils/100 leukocytes"], ["basophil"], []),
        "LAB1317": ("Large unstained cells as a percentage", ["luc", "large unstained cells"], ["unstained"], []),
        "LAB1325": ("Segmented neutrophils as a percentage", ["neutròfils segmentats", "segmented neutrophils"], ["segmented", "neutrophil"], []),
        "LAB1326": ("Band neutrophils as a percentage", ["neutròfils no segmentats", "band form neutrophils"], ["band", "neutrophil"], []),
        "LAB1327": ("Eosinophils as a percentage", ["eosinòfils"], ["eosinophil"], []),
        "LAB1328": ("Basophils as a percentage", ["basòfils"], ["basophil"], []),
        "LAB1329": ("Lymphocytes as a percentage", ["limfòcits"], ["lymphocyte"], []),
        "LAB1330": ("Monocytes as a percentage", ["monòcits"], ["monocyte"], []),
        "LAB1332": ("Myelocytes as a percentage", ["mielòcits", "myelocytes"], ["myelocyte"], []),
        "LAB1362": ("Reticulocytes as a percentage", ["reticulòcits", "reticulocytes/100 erythrocytes"], ["reticulocyte"], []),
    }
    built = []
    for code, (meaning, phrases, tokens, exclude) in absolute.items():
        built.append(rule(
            [code], meaning, phrases, tokens,
            property_any=["count", "number"],
            property_forbidden=["percent", "percentage", "/100", "fraction", "ratio", "volume", "antigen"],
            exclude=exclude + ["urine", "csf", "fluid"],
            limitation="The source does not state the specimen or the method. Concepts that add either one were not selected.",
        ))
    for code, (meaning, phrases, tokens, exclude) in relative.items():
        built.append(rule(
            [code], meaning, phrases, tokens,
            property_any=["percent", "percentage", "/100", "fraction", "ratio", "proportion"],
            property_forbidden=["[#/volume]"],
            exclude=exclude + ["urine", "csf", "fluid"],
            limitation="The percentage is taken from the unit text. The source does not state the specimen or the method.",
        ))
    return built


def mapping_rules() -> dict[str, dict]:
    """One rule per Hospital 1 local code. Phrases are search text, not concept ids."""
    rules = _cell_rules()
    extra = [
        rule(["LAB1302"], "Mean platelet volume", ["volum plaquetari mig", "mean platelet volume"], ["mean", "platelet", "volume"], exclude=["distribution", "width"], limitation="Specimen and method are not in the source."),
        rule(["LAB1320"], "Mean corpuscular volume", ["volum eritrocitari mig", "mean corpuscular volume", "vcm", "mcv"], ["mean", "corpuscular", "volume"], exclude=["distribution", "hemoglobin"], also_allowed=["erythrocyte", "mcv", "vcm", "red", "cell"], limitation="VCM is the abbreviation present in the source. Specimen and method are not stated."),
        rule(["LAB1321"], "Mean corpuscular hemoglobin", ["hemoglobina eritrocitària", "mean corpuscular hemoglobin", "hcm"], ["mean", "corpuscular", "hemoglobin"], exclude=["concentration", "distribution"], limitation="The parenthetical description is truncated at 30 characters. HCM is the abbreviation in the source. Specimen and method are not stated."),
        rule(["LAB1322"], "Mean corpuscular hemoglobin concentration", ["mean corpuscular hemoglobin concentration", "ccmh"], ["mean", "corpuscular", "hemoglobin", "concentration"], exclude=["distribution", "a1c"], limitation="The parenthetical description is truncated. CCMH is the abbreviation in the source."),
        rule(["LABCHCM"], "Mean corpuscular hemoglobin concentration", ["mean corpuscular hemoglobin concentration", "chcm"], ["hemoglobin", "concentration"], exclude=["a1c", "glycosyl", "plasma", "urine", "free"], limitation="CHCM is the abbreviation in the source. The rest of the description is truncated, so corpuscular is not treated as a word present in the description."),
        rule(["LAB1323"], "Erythrocyte distribution width", ["amplada de la distribució", "erythrocyte distribution width", "red cell distribution width"], ["distribution", "width"], property_any=["erythrocyte", "red"], exclude=["hemoglobin", "platelet"], also_allowed=["red", "cell", "erythrocyte"], limitation="ADE is the abbreviation in the source. The parenthetical text is truncated. The unit is %."),
        rule(["LAB1324"], "Hemoglobin distribution width", ["hemoglobin distribution width", "hdw"], ["hemoglobin", "distribution", "width"], exclude=["erythrocyte", "platelet", "red cell"], limitation="HDW is the abbreviation in the source. The parenthetical text is truncated. The unit is g/L, which separates it from the percentage distribution width."),
        rule(["LABWUPDWN"], "Platelet distribution width in neonates", ["pdw", "platelet distribution width"], ["platelet", "distribution", "width"], specimen=["neonate", "neonatal"], limitation="The source says PDW neonats, so the neonatal population is stated. The specimen is not stated."),
        rule(["LAB1314"], "Hemoglobin measurement", ["hemoglobina", "hemoglobin", "hemoglobin measurement"], ["hemoglobin"], exclude=["a1c", "glycosyl", "fetal", "oxy", "carboxy", "methemo", "plasma", "urine", "free", "distribution"], limitation="Specimen and method are not in the source."),
        rule(["LAB1319"], "Hematocrit", ["hematòcrit", "hematocrit"], ["hematocrit"], exclude=["urine", "platelet"], limitation="The unit is L/L. Specimen and method are not stated. Platelet hematocrit is a different test."),
        rule(["LAB2404"], "Aspartate aminotransferase measurement", ["aspartat aminotransferasa", "aspartate aminotransferase"], ["aspartate", "aminotransferase"], exclude=["mitochondrial"], limitation="The description is truncated after ASA. Specimen and method are not stated."),
        rule(["LAB2405"], "Alanine aminotransferase measurement", ["alanin aminotransferasa", "alanine aminotransferase", "alat"], ["alanine", "aminotransferase"], exclude=["mitochondrial"], limitation="Specimen and method are not stated."),
        rule(["LAB2406"], "Gamma glutamyl transferase measurement", ["gamma glutamil transpeptidasa", "gamma glutamyl transferase", "gamma glutamyl transpeptidase"], ["gamma", "glutamyl", "transferase"], limitation="The source says transpeptidasa. Transferase is the usual Athena name for the same enzyme. Specimen and method are not stated."),
        rule(["LAB2407"], "Total bilirubin measurement", ["bilirrubina total", "total bilirubin", "bilirubin, total"], ["bilirubin", "total"], exclude=["direct", "indirect", "conjugated", "neonatal"], limitation="Specimen and method are not stated."),
        rule(["LAB2408"], "Conjugated bilirubin measurement", ["bilirrubina conjugada", "conjugated bilirubin"], ["conjugated", "bilirubin"], exclude=["unconjugated", "indirect", "total"], limitation="Conjugated is not treated as the same concept as direct bilirubin."),
        rule(["LAB135"], "Direct bilirubin measurement", ["bilirrubina directa", "direct bilirubin"], ["direct", "bilirubin"], exclude=["indirect", "total", "conjugated"], limitation="Direct is not treated as the same concept as conjugated bilirubin."),
        rule(["LABBILLIS"], "Indirect bilirubin measurement", ["bilirrubina indirecta", "indirect bilirubin"], ["indirect", "bilirubin"], exclude=["direct", "total", "conjugated"], limitation="Specimen and method are not stated."),
        rule(["LAB2410"], "Alkaline phosphatase measurement", ["fosfatasa alcalina", "alkaline phosphatase"], ["alkaline", "phosphatase"], exclude=["bone", "intestinal", "isoenzyme", "heat"], limitation="The source does not identify an isoenzyme."),
        rule(["LAB2419"], "Lactate dehydrogenase measurement", ["lactat deshidrogenasa", "lactate dehydrogenase", "ldh"], ["lactate", "dehydrogenase"], exclude=["isoenzyme"], limitation="LDH is the abbreviation in the source. Isoenzyme is not stated."),
        rule(["LAB2422"], "Glucose measurement", ["glucosa", "glucose"], ["glucose"], exclude=["tolerance", "urine", "mean", "average", "challenge", "post", "cerebrospinal", "csf"], limitation="Specimen and method are not stated."),
        rule(["LAB2466"], "Blood urea nitrogen measurement", ["bun", "blood urea nitrogen", "urea nitrogen"], ["urea", "nitrogen"], specimen=["blood"], exclude=["urine", "ratio", "creatinine"], limitation="Blood is taken from the abbreviation BUN, which is the source text. The method is not stated."),
        rule(["LAB2467"], "Creatinine measurement", ["creatinina", "creatinine"], ["creatinine"], exclude=["clearance", "urine", "ratio"], limitation="Specimen and method are not stated."),
        rule(["LAB2469"], "Total cholesterol measurement", ["colesterol total", "total cholesterol", "cholesterol, total"], ["cholesterol", "total"], exclude=["hdl", "ldl", "ratio", "non"], limitation="Specimen and method are not stated."),
        rule(["LAB2476"], "Triglyceride measurement", ["triglicèrids", "triglyceride", "triglycerides"], ["triglyceride"], exclude=["urine"], limitation="Specimen and method are not stated."),
        rule(["LAB2492"], "Creatine kinase measurement", ["creatín quinasa", "creatine kinase", "ck"], ["creatine", "kinase"], exclude=["isoenzyme", "kinase mb", "ck-mb", "ck mb"], limitation="CK is the abbreviation in the source. An isoenzyme is not stated."),
        rule(["LAB2498"], "Total protein measurement", ["proteïnes totals", "total protein", "protein, total"], ["protein", "total"], exclude=["urine", "csf", "electrophoresis", "fraction"], limitation="Specimen and method are not stated."),
        rule(["LAB1782"], "Albumin measurement", ["albúmina", "albumin"], ["albumin"], exclude=["urine", "ratio", "globulin", "glycated"], limitation="Specimen and method are not stated."),
        rule(["LAB2505"], "Amylase measurement", ["amilasa", "amylase"], ["amylase"], exclude=["urine", "pancreatic", "salivary"], limitation="The source does not say whether the test is total, pancreatic, or salivary."),
        rule(["LAB2506"], "Lipase measurement", ["lipasa", "lipase"], ["lipase"], exclude=["urine"], limitation="Specimen and method are not stated."),
        rule(["LAB2507"], "Sodium measurement", ["sodi", "sodium"], ["sodium"], exclude=["urine", "fractional"], limitation="Specimen is not stated. The unit mEq/L is not used as a concept id."),
        rule(["LAB2508"], "Potassium measurement", ["potasi", "potassium"], ["potassium"], exclude=["urine", "fractional"], limitation="Specimen is not stated."),
        rule(["LAB2509"], "Chloride measurement", ["clor", "chloride"], ["chloride"], exclude=["urine"], limitation="Specimen is not stated."),
        rule(["LAB2511"], "Calcium measurement", ["calci", "calcium"], ["calcium"], exclude=["ionized", "ionised", "urine"], limitation="The source says Calci, not ionized calcium."),
        rule(["LAB2513"], "Phosphorus measurement", ["fòsfor", "fósfor", "phosphorus", "phosphate"], ["phosphorus"], exclude=["urine"], limitation="Fósfor is searched as phosphorus. A phosphate concept is not selected unless its name is exactly one of the search phrases and it is the only usable concept."),
        rule(["LABPP"], "Phosphorus measurement in plasma", ["fòsfor, plasma", "phosphorus", "phosphate"], ["phosphorus"], specimen=["plasma"], exclude=["urine"], limitation="Plasma is stated. Phosphorus is not replaced by phosphate unless that is the only usable concept name."),
        rule(["LAB2514"], "Magnesium measurement", ["magnesi", "magnesium"], ["magnesium"], exclude=["urine"], limitation="Specimen and method are not stated."),
        rule(["LAB2549"], "Lactate measurement", ["lactat", "lactate"], ["lactate"], exclude=["dehydrogenase"], limitation="Specimen and method are not stated."),
        rule(["LAB2575"], "C-reactive protein measurement", ["proteïna c reactiva", "c reactive protein", "c-reactive protein", "pcr"], ["reactive", "protein", "c"], exclude=["high", "point"], limitation="PCR is the abbreviation in the source. High-sensitivity and point-of-care are not stated."),
        rule(["LAB3810"], "Ferritin measurement", ["ferritina", "ferritin"], ["ferritin"], limitation="Specimen and method are not stated."),
        rule(["LABDDC"], "D-dimer measurement in serum", ["dimer d quantitatiu, sèrum", "d-dimer", "fibrin d-dimer"], ["dimer", "d"], specimen=["serum"], exclude=["urine"], limitation="Serum is stated. Quantitative is stated. The method is not stated."),
        rule(["LABDDCC"], "D-dimer measurement", ["dímer d quantitatiu", "d-dimer", "fibrin d-dimer"], ["dimer", "d"], exclude=["urine"], limitation="Quantitative is stated. Specimen and method are not stated."),
        rule(["LABPCTURU"], "Procalcitonin measurement in plasma", ["procalcitonina, plasma", "procalcitonin"], ["procalcitonin"], specimen=["plasma"], limitation="Plasma is stated. The method is not stated."),
        rule(["LABNTBNPU"], "NT-proBNP measurement in plasma", ["nt-probnp, plasma", "nt-probnp", "n-terminal pro b-type natriuretic peptide"], ["probnp"], specimen=["plasma"], limitation="NT-proBNP and plasma are stated. A BNP concept that is not the N-terminal pro form is excluded by the token."),
        rule(["LABTROPSU"], "High-sensitivity troponin I measurement", ["troponina i", "troponin i", "troponin i measurement"], ["troponin"], property_any=["sensitiv"], exclude=["troponin t", "troponin c"], limitation="The description is truncated after sensibilita. Troponin I and high sensitivity are both visible. The specimen is not stated."),
        rule(["LABGF"], "Calculated glomerular filtration rate", ["filtrat glomerular calculat", "glomerular filtration rate"], ["glomerular", "filtration"], method=["calculated", "estimate", "estimated", "calculation"], limitation="Calculat is stated. The formula is truncated after [C and is not inferred."),
        rule(["LAB1100"], "Prothrombin time", ["temps de protrombina", "prothrombin time"], ["prothrombin", "time"], property_forbidden=["ratio", "inr", "percent", "percentage", "activity"], limitation="The description itself says (seg). Specimen and method are not stated."),
        rule(["LAB1118"], "Prothrombin time as a percentage", ["temps de protrombina", "prothrombin activity"], ["prothrombin"], property_any=["percent", "percentage", "activity"], property_forbidden=["inr"], limitation="The description itself says (%). This is not mapped to the seconds result or to INR."),
        rule(["LAB1173"], "International normalized ratio", ["inr", "international normalized ratio"], ["inr"], limitation="INR is the source description. No unit is recorded."),
        rule(["LABTPR"], "Prothrombin time ratio", ["temps de protrombina, rati", "prothrombin time ratio", "prothrombin ratio"], ["prothrombin", "ratio"], property_forbidden=["inr"], limitation="Rati is not treated as INR."),
        rule(["LAB1101", "LABAPTTR"], "Partial thromboplastin time", ["temps de tromboplastina parcia", "partial thromboplastin time", "activated partial thromboplastin time"], ["partial", "thromboplastin"], method=["activated"], property_forbidden=["ratio"], limitation="The description is truncated at parcia. It does not say activated, so the more general partial thromboplastin time is proposed when both names exist."),
        rule(["LAB1102"], "Fibrinogen measurement", ["fibrinogen", "fibrinogen"], ["fibrinogen"], exclude=["degradation", "split", "antigen"], limitation="Specimen and method are not stated."),
        rule(["LABHIPOC"], "Hypochromic erythrocytes as a percentage", ["hematies hipocròmics", "hypochromic erythrocytes"], ["hypochromic"], property_any=["percent", "percentage", "/100", "fraction"], limitation="The unit is %. Specimen and method are not stated."),
        rule(["LABHMACR"], "Macrocytes as a percentage", ["macròcits", "macrocytes"], ["macrocyte"], property_any=["percent", "percentage", "/100", "fraction"], limitation="The unit is %. Specimen and method are not stated."),
        rule(["LABHMIC"], "Microcytes as a percentage", ["micròcits", "microcytes"], ["microcyte"], property_any=["percent", "percentage", "/100", "fraction"], limitation="The unit is %. Specimen and method are not stated."),
    ]
    extra.extend(_gas_rules())
    rules.extend(extra)
    by_code = {}
    for item in rules:
        for code in item["codes"]:
            if code in by_code:
                raise RuntimeError(f"Duplicate mapping rule for {code}.")
            by_code[code] = item
    return by_code


def _gas_rules() -> list[dict]:
    arterial = ["arterial", "blood"]
    venous = ["venous", "blood"]
    rows = [
        rule(["LAB3070", "LABRPAPH"], "Arterial blood pH", ["ph arterial", "arterial blood ph", "ph of arterial blood"], ["ph"], specimen=arterial, limitation="Arterial is stated. The method and temperature correction are not stated."),
        rule(["LAB3082"], "Venous blood pH", ["ph venos", "venous blood ph"], ["ph"], specimen=venous, limitation="Venous is stated. The method is not stated."),
        rule(["LAB3071", "LABRPAPCO2"], "Arterial partial pressure of carbon dioxide", ["pco2 arterial", "partial pressure of carbon dioxide"], ["carbon", "dioxide"], specimen=arterial, exclude=["total", "bicarbonate"], limitation="Arterial pCO2 is stated. Temperature correction is not stated."),
        rule(["LAB3083"], "Venous partial pressure of carbon dioxide", ["pco2 venosa", "partial pressure of carbon dioxide"], ["carbon", "dioxide"], specimen=venous, exclude=["total", "bicarbonate"], limitation="Venous pCO2 is stated."),
        rule(["LAB3072", "LABRPAPO2"], "Arterial partial pressure of oxygen", ["po2 arterial", "partial pressure of oxygen"], ["oxygen"], specimen=arterial, exclude=["saturation", "content", "fraction"], limitation="Arterial pO2 is stated. Saturation concepts are excluded."),
        rule(["LAB3084"], "Venous partial pressure of oxygen", ["po2 venosa"], ["oxygen"], specimen=venous, exclude=["saturation", "content", "fraction"], limitation="Venous pO2 is stated."),
        rule(["LAB3073", "LABRPAHCO3"], "Actual arterial bicarbonate", ["bicarbonat actual arterial", "bicarbonate"], ["bicarbonate"], specimen=arterial, exclude=["standard"], limitation="Actual bicarbonate and arterial blood are stated. Standard bicarbonate is excluded."),
        rule(["LAB3085"], "Actual venous bicarbonate", ["bic. actual venós", "bicarbonate"], ["bicarbonate"], specimen=venous, exclude=["standard"], limitation="Bic. is the abbreviation in the source. Venous and actual are stated."),
        rule(["LAB3076"], "Standard arterial bicarbonate", ["bicarbonat estàndar arterial", "standard bicarbonate"], ["bicarbonate", "standard"], specimen=arterial, limitation="Standard and arterial are stated."),
        rule(["LAB3088"], "Standard venous bicarbonate", ["bicarbonat estàndar venós", "standard bicarbonate"], ["bicarbonate", "standard"], specimen=venous, limitation="Standard and venous are stated."),
        rule(["LAB3074", "LABRPACO2T"], "Arterial total carbon dioxide", ["tco2 arterial", "total carbon dioxide"], ["carbon", "dioxide"], specimen=arterial, property_any=["total"], exclude=["partial", "pressure", "pco2"], limitation="Total CO2 and arterial are stated."),
        rule(["LAB3086"], "Venous total carbon dioxide", ["tco2 venosa", "total carbon dioxide"], ["carbon", "dioxide"], specimen=venous, property_any=["total"], exclude=["partial", "pressure"], limitation="Total CO2 and venous are stated."),
        rule(["LAB3075", "LABRPAEXB"], "Arterial base excess", ["excés de base arterial", "base excess"], ["base", "excess"], specimen=arterial, limitation="Arterial base excess is stated. Standard versus actual base excess is not further specified when the description only says excés de base."),
        rule(["LAB3087"], "Venous base excess", ["excés de base venós", "base excess"], ["base", "excess"], specimen=venous, limitation="Venous base excess is stated."),
        rule(["LAB3077", "LABRPASO2"], "Arterial oxygen saturation", ["sat. per oxígen", "oxygen saturation"], ["oxygen", "saturation"], specimen=arterial, exclude=["mixed", "venous"], limitation="The description states saturation, oxygen, and arterial blood. The text is truncated on one code."),
        rule(["LAB3089"], "Venous oxygen saturation", ["sat. per oxígen hb venosa", "oxygen saturation"], ["oxygen", "saturation"], specimen=venous, exclude=["arterial", "mixed"], limitation="Venous oxygen saturation is stated."),
        rule(["LAB2567"], "Ionized calcium in venous blood", ["calci ionitzat, sang venosa", "ionized calcium"], ["calcium"], specimen=venous, property_any=["ioniz"], exclude=["total"], limitation="Ionized calcium and venous blood are stated."),
        rule(["LABCAISA", "LABRPACAI"], "Ionized calcium in arterial blood", ["calci ionitzat, sang arterial", "calci ionizat, sang arterial", "ionized calcium"], ["calcium"], specimen=arterial, property_any=["ioniz"], exclude=["total"], limitation="Ionized calcium and arterial blood are stated. One description spells ionizat."),
        rule(["LABAGAP"], "Anion gap in venous blood", ["anion gap, sang venosa", "anion gap"], ["anion", "gap"], specimen=venous, limitation="Venous blood is stated. Including or excluding potassium is not stated."),
        rule(["LABFO2SA"], "Oxyhemoglobin fraction", ["fracció doxihemoglobina", "oxyhemoglobin"], ["oxyhemoglobin"], specimen=["blood"], property_any=["fraction", "percent", "saturation"], limitation="The description is truncated after sang. Fraction and oxyhemoglobin are visible."),
        rule(["LABRPACBX"], "Carboxyhemoglobin in arterial blood", ["carboxihemoglobina, sang arter", "carboxyhemoglobin"], ["carboxyhemoglobin"], specimen=arterial, limitation="The description is truncated after arter. Arterial blood is visible."),
        rule(["LABRPACL"], "Chloride in arterial blood", ["cloruro, sang arterial", "chloride"], ["chloride"], specimen=arterial, limitation="Arterial blood is stated."),
        rule(["LABRPAGLU"], "Glucose in arterial blood", ["glucosa, sang arterial", "glucose"], ["glucose"], specimen=arterial, exclude=["tolerance", "urine", "mean"], limitation="Arterial blood is stated."),
        rule(["LABRPAHCT"], "Hematocrit of arterial blood", ["hematòcrit, sang arterial", "hematocrit"], ["hematocrit"], specimen=arterial, limitation="Arterial blood is stated. The unit is %."),
        rule(["LABRPAHGB"], "Hemoglobin in arterial blood", ["hemoglobina, sang arterial", "hemoglobin"], ["hemoglobin"], specimen=arterial, exclude=["a1c", "oxy", "carboxy", "methemo"], limitation="Arterial blood is stated."),
        rule(["LABRPAK"], "Potassium in arterial blood", ["potasi, sang arterial", "potassium"], ["potassium"], specimen=arterial, limitation="Arterial blood is stated."),
        rule(["LABRPALAC"], "Lactate in arterial blood", ["lactat, sang arterial", "lactate"], ["lactate"], specimen=arterial, exclude=["dehydrogenase"], limitation="Arterial blood is stated."),
        rule(["LABRPAMGB"], "Methemoglobin in arterial blood", ["metahemoglobina, sang arterial", "methemoglobin"], ["methemoglobin"], specimen=arterial, limitation="Arterial blood is stated."),
        rule(["LABRPANA"], "Sodium in arterial blood", ["sodi, sang arterial", "sodium"], ["sodium"], specimen=arterial, limitation="Arterial blood is stated."),
    ]
    return rows


def _name_constraints(concept, item: dict) -> tuple[bool, str]:
    """Judge specimen, method, and property from the concept name, not from a synonym."""
    if concept.vocabulary_id not in {"LOINC", "SNOMED"}:
        return False, "vocabulary"
    if concept.domain_id != "Measurement":
        return False, "domain"
    if not concept.is_standard(AS_OF_DATE):
        return False, "not_standard"
    folded = _norm_name(concept.concept_name)
    for snippet in (*NOISE_SNIPPETS, *item["exclude"]):
        if snippet and snippet in folded:
            return False, "excluded_term"
    for snippet in item["property_forbidden"]:
        if snippet and snippet in folded:
            return False, "property"
    name_words = words_of(concept.concept_name)
    extra_specimen = (name_words & SPECIMEN_WORDS) - item["specimen"]
    extra_method = (name_words & METHOD_WORDS) - item["method"]
    if extra_specimen or extra_method:
        return False, "specimen_or_method"
    if item["property_any"] and not any(snippet in folded for snippet in item["property_any"]):
        return False, "property"
    return True, ""


def _tokens_match(item: dict, names: list[str]) -> bool:
    if not item["tokens"]:
        return True
    return any(all(token_in(token, words_of(name)) for token in item["tokens"]) for name in names)


def _general_name(concept, item: dict) -> bool:
    """True when the name is the component plus measurement words, without another analyte."""
    allowed = set(GENERAL_WORDS) | set(item["specimen"]) | set(item["method"]) | set(item["tokens"]) | set(item["also_allowed"])
    for word in words_of(concept.concept_name):
        if word in allowed:
            continue
        if any(word == f"{token}s" or word == f"{token}es" for token in item["tokens"] if len(token) > 3):
            continue
        return False
    return True


def collect_candidates(rules: dict[str, dict]) -> tuple[dict[int, object], dict[int, list[str]], dict[str, list[tuple[int, str]]]]:
    """Stream Athena once for names and once for synonyms. Do not rewrite the vocabulary cache."""
    phrases = set()
    tokens = set()
    for item in rules.values():
        phrases |= item["phrases"]
        tokens.update(token for token in item["tokens"] if len(token) > 3)
    concepts: dict[int, object] = {}
    archive, text, reader, header = _open_tsv(find_vocabulary_zip(), "CONCEPT.csv")
    try:
        for row_number, row in enumerate(reader, start=2):
            if row_number % 2_000_000 == 0:
                print(f"  CONCEPT rows read: {row_number - 1}", flush=True)
            if len(row) != 10 or row[5] != "S" or row[2] != "Measurement":
                continue
            if row[3] not in {"LOINC", "SNOMED"}:
                continue
            if row[9] != "" or row[7] > AS_OF_DATE or row[8] < AS_OF_DATE:
                continue
            folded = _norm_name(row[1])
            name_words = set(WORD_RE.findall(folded))
            token_hit = any(token_in(token, name_words) for token in tokens)
            if folded not in phrases and not token_hit:
                continue
            from vocabulary import Concept
            concept = Concept(
                concept_id=int(row[0]), concept_name=row[1], domain_id=row[2],
                vocabulary_id=row[3], concept_class_id=row[4], standard_concept=row[5],
                concept_code=row[6], valid_start_date=row[7], valid_end_date=row[8],
                invalid_reason=row[9],
            )
            concepts[concept.concept_id] = concept
    finally:
        text.close()
        archive.close()
    print(f"Measurement concepts retained for review: {len(concepts)}", flush=True)

    synonyms: dict[int, list[str]] = defaultdict(list)
    phrase_hits: dict[str, list[tuple[int, str]]] = defaultdict(list)
    archive, text, reader, header = _open_tsv(find_vocabulary_zip(), "CONCEPT_SYNONYM.csv")
    try:
        for row_number, row in enumerate(reader, start=2):
            if row_number % 2_000_000 == 0:
                print(f"  CONCEPT_SYNONYM rows read: {row_number - 1}", flush=True)
            if len(row) != 3:
                continue
            concept_id = int(row[0])
            folded = _norm_name(row[1])
            if concept_id in concepts:
                synonyms[concept_id].append(row[1])
            if folded in phrases:
                phrase_hits[folded].append((concept_id, row[1]))
    finally:
        text.close()
        archive.close()
    missing = {concept_id for hits in phrase_hits.values() for concept_id, _name in hits if concept_id not in concepts}
    if missing:
        print(f"Resolving {len(missing)} synonym concepts", flush=True)
        archive, text, reader, header = _open_tsv(find_vocabulary_zip(), "CONCEPT.csv")
        try:
            for row in reader:
                if len(row) != 10:
                    continue
                concept_id = int(row[0])
                if concept_id not in missing:
                    continue
                from vocabulary import Concept
                concepts[concept_id] = Concept(
                    concept_id=concept_id, concept_name=row[1], domain_id=row[2],
                    vocabulary_id=row[3], concept_class_id=row[4], standard_concept=row[5],
                    concept_code=row[6], valid_start_date=row[7], valid_end_date=row[8],
                    invalid_reason=row[9],
                )
                missing.remove(concept_id)
                if not missing:
                    break
        finally:
            text.close()
            archive.close()
    return concepts, synonyms, phrase_hits


def choose_candidate(item: dict, concepts: dict, synonyms: dict, phrase_hits: dict, source_texts: set[str]) -> dict:
    usable = []
    rejected_specific = 0
    phrase_ids = {
        concept_id
        for phrase in item["phrases"]
        for concept_id, _synonym in phrase_hits.get(phrase, [])
    }
    for concept in concepts.values():
        names = [concept.concept_name, *synonyms.get(concept.concept_id, [])]
        matched = concept.concept_id in phrase_ids or _tokens_match(item, names)
        if not matched:
            continue
        allowed, reason = _name_constraints(concept, item)
        if not allowed:
            if reason == "specimen_or_method":
                rejected_specific += 1
            continue
        usable.append(concept)
    general = [concept for concept in usable if _general_name(concept, item)]
    if not general:
        limitations = [item["limitation"]] if item["limitation"] else []
        if rejected_specific:
            limitations.append(
                f"{rejected_specific} concepts mention the analyte and add a specimen or a method that is not in the source."
            )
        limitations.append("No current standard concept is limited to this analyte and a measurement word.")
        chosen = _empty(
            "insufficient_information",
            "Every candidate adds a specimen, a method, or another analyte that the source does not state.",
        )
        chosen["limitations"] = " ".join(part for part in limitations if part)
        return chosen
    usable = general
    if len(usable) > 1:
        word_sets = {concept.concept_id: words_of(concept.concept_name) for concept in usable}
        narrow = [
            concept for concept in usable
            if all(word_sets[concept.concept_id] <= word_sets[other.concept_id] for other in usable)
        ]
        if len(narrow) == 1:
            usable = narrow
    preferred = [
        concept for concept in usable
        if _norm_name(concept.concept_name).endswith((" count", " measurement", " level"))
    ]
    if len(preferred) == 1:
        usable = preferred
    exact_source = []
    exact_translation = []
    for concept in usable:
        names = {_norm_name(concept.concept_name)}
        names.update(_norm_name(name) for name in synonyms.get(concept.concept_id, []))
        for phrase, hits in phrase_hits.items():
            if phrase in item["phrases"] and any(concept_id == concept.concept_id for concept_id, _name in hits):
                names.add(phrase)
        if names & source_texts:
            exact_source.append(concept)
        elif names & item["phrases"]:
            exact_translation.append(concept)

    def pack(concept, decision: str, evidence: str) -> dict:
        validity = "current" if concept.is_current(AS_OF_DATE) else (concept.invalid_reason or "not_current")
        return {
            "candidate_vocabulary": concept.vocabulary_id,
            "candidate_concept_code": concept.concept_code,
            "candidate_concept_id": concept.concept_id,
            "candidate_concept_name": concept.concept_name,
            "candidate_domain": concept.domain_id,
            "standard_concept": concept.standard_concept,
            "validity": validity,
            "mapping_evidence": evidence,
            "proposed_decision": decision,
        }

    limitations = [item["limitation"]] if item["limitation"] else []
    if rejected_specific:
        limitations.append(
            f"{rejected_specific} current standard Measurement concepts were set aside because the name adds a specimen or a method that is not in the source."
        )
    if len(exact_source) == 1:
        chosen = pack(exact_source[0], "supported_mapping", "The repaired source description matches a current standard Measurement concept name or synonym.")
    elif len(exact_source) > 1:
        limitations.append("Several concepts match the source text: " + "; ".join(concept.concept_name for concept in exact_source[:6]))
        chosen = _empty("ambiguous_mapping", "More than one concept matches the source text.")
    elif len(exact_translation) == 1:
        chosen = pack(
            exact_translation[0],
            "probable_mapping_requires_review",
            "One current standard Measurement concept name matches the English translation or the abbreviation. The source string itself is not that name.",
        )
    elif len(exact_translation) > 1:
        limitations.append("Several translated names match: " + "; ".join(concept.concept_name for concept in exact_translation[:6]))
        chosen = _empty("ambiguous_mapping", "More than one translated concept name matches.")
    elif len(usable) == 1:
        chosen = pack(
            usable[0],
            "probable_mapping_requires_review",
            "One current standard Measurement concept contains the component tokens and does not add a specimen or method.",
        )
    elif len(usable) > 1:
        limitations.append("Several general concepts remain: " + "; ".join(f"{concept.vocabulary_id} {concept.concept_id} {concept.concept_name}" for concept in usable[:6]))
        chosen = _empty("ambiguous_mapping", "More than one general Measurement concept remains.")
    else:
        chosen = _empty("insufficient_information", "No current standard Measurement concept met the component, specimen, and property constraints.")
    chosen["limitations"] = " ".join(part for part in limitations if part)
    return chosen


def _empty(decision: str, evidence: str) -> dict:
    return {
        "candidate_vocabulary": "",
        "candidate_concept_code": "",
        "candidate_concept_id": "",
        "candidate_concept_name": "",
        "candidate_domain": "",
        "standard_concept": "",
        "validity": "",
        "mapping_evidence": evidence,
        "proposed_decision": decision,
    }


def normalized_descriptions(descriptions: set[str]) -> tuple[str, str]:
    repaired = []
    for description in sorted(descriptions):
        fixed = repair_text(description)
        if fixed not in repaired:
            repaired.append(fixed)
    readable = [text for text in repaired if "Ã" not in text and "Â" not in text]
    chosen = readable or repaired
    return " | ".join(sorted(descriptions)), " | ".join(chosen)


def hospital1_review(rows: list[dict], concepts, synonyms, phrase_hits) -> list[dict]:
    rules = mapping_rules()
    grouped = defaultdict(lambda: {"n": 0, "descriptions": set(), "units": set()})
    for row in rows:
        if row["hospital"] != "Hospital 1":
            continue
        grouped[row["code"]]["n"] += 1
        if row["description"]:
            grouped[row["code"]]["descriptions"].add(row["description"])
        grouped[row["code"]]["units"].add(row["unit"])
    missing = set(grouped) - set(rules)
    if missing:
        raise RuntimeError(f"Hospital 1 codes without a review rule: {sorted(missing)}")
    review = []
    for code, item in sorted(grouped.items()):
        original, normalized = normalized_descriptions(item["descriptions"])
        source_texts = {_norm_name(text) for text in normalized.split(" | ") if text}
        chosen = choose_candidate(rules[code], concepts, synonyms, phrase_hits, source_texts)
        review.append({
            "local_code": code,
            "original_descriptions": original,
            "normalized_description": normalized,
            "clinical_meaning": rules[code]["meaning"],
            "original_units": " | ".join(sorted(item["units"])),
            "row_count": item["n"],
            **chosen,
        })
    return review


def _numbers(values: list[str]) -> list[float]:
    parsed = []
    for value in values:
        if classify_result(value) not in {"numeric_integer", "numeric_decimal_point"}:
            continue
        parsed.append(float(value))
    return parsed


def _quantile(values: list[float], fraction: float) -> str:
    if not values:
        return ""
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return f"{ordered[lower] * (1 - weight) + ordered[upper] * weight:.6g}"


def crosswalk_review(rows: list[dict], h1_review: list[dict]) -> list[dict]:
    h1_decision = {item["local_code"]: item for item in h1_review}
    by_code = defaultdict(lambda: {"rows": [], "units": set(), "missing_unit": 0})
    for row in rows:
        if row["code_kind"] != "local" or not row["code"]:
            continue
        bucket = by_code[(row["code"], row["hospital"])]
        bucket["rows"].append(row["result"])
        if row["unit"]:
            bucket["units"].add(row["unit"])
        else:
            bucket["missing_unit"] += 1
    h1_codes = {code for code, hospital in by_code if hospital == "Hospital 1"}
    h3_codes = {code for code, hospital in by_code if hospital == "Hospital 3"}
    shared = h1_codes & h3_codes
    review = []
    for code in sorted(h3_codes):
        h3 = by_code[(code, "Hospital 3")]
        h3_values = _numbers(h3["rows"])
        group = "shared" if code in shared else "hospital_3_only"
        record = {
            "local_code": code,
            "code_group": group,
            "h1_rows": 0,
            "h3_rows": len(h3["rows"]),
            "h1_description": "",
            "h1_units": "",
            "h3_units": " | ".join(sorted(h3["units"])),
            "h1_missing_unit": 0,
            "h3_missing_unit": h3["missing_unit"],
            "same_unit_set": "",
            "h1_min": "", "h1_p25": "", "h1_median": "", "h1_p75": "", "h1_max": "",
            "h3_min": _quantile(h3_values, 0), "h3_p25": _quantile(h3_values, 0.25),
            "h3_median": _quantile(h3_values, 0.5), "h3_p75": _quantile(h3_values, 0.75),
            "h3_max": _quantile(h3_values, 1),
            "distribution_note": "",
            "additional_evidence": "Hospital 3 has no description column.",
            "proposed_decision": "insufficient_information",
        }
        if code in shared:
            h1 = by_code[(code, "Hospital 1")]
            h1_values = _numbers(h1["rows"])
            same_units = h1["units"] == h3["units"]
            record.update({
                "h1_rows": len(h1["rows"]),
                "h1_description": h1_decision[code]["normalized_description"],
                "h1_units": " | ".join(sorted(h1["units"])),
                "h1_missing_unit": h1["missing_unit"],
                "same_unit_set": same_units,
                "h1_min": _quantile(h1_values, 0), "h1_p25": _quantile(h1_values, 0.25),
                "h1_median": _quantile(h1_values, 0.5), "h1_p75": _quantile(h1_values, 0.75),
                "h1_max": _quantile(h1_values, 1),
            })
            if not same_units:
                record["distribution_note"] = "Unit text differs, so the numeric distributions are not used as identity evidence."
                record["proposed_decision"] = "do_not_crosswalk_unit_mismatch"
            else:
                record["distribution_note"] = _distribution_note(h1_values, h3_values)
                h1_status = h1_decision[code]["proposed_decision"]
                record["additional_evidence"] = f"Hospital 1 proposal is {h1_status}. Matching unit text and a similar distribution are complementary evidence, not confirmation."
                if h1_status in {"supported_mapping", "probable_mapping_requires_review"} and h1_decision[code]["candidate_concept_id"]:
                    record["proposed_decision"] = "provisional_crosswalk_requires_review"
                else:
                    record["proposed_decision"] = "shared_unit_without_h1_concept"
        review.append(record)
    shared_rows = [row for row in review if row["code_group"] == "shared"]
    if len(shared_rows) != 77:
        raise RuntimeError(f"Expected 77 shared codes, found {len(shared_rows)}.")
    only_rows = [row for row in review if row["code_group"] == "hospital_3_only"]
    if len(only_rows) != 65:
        raise RuntimeError(f"Expected 65 Hospital 3-only codes, found {len(only_rows)}.")
    return review


def _distribution_note(left: list[float], right: list[float]) -> str:
    if len(left) < 5 or len(right) < 5:
        return "Fewer than 5 numeric results on one side, so the distribution is not compared."
    left_q = sorted(left)
    right_q = sorted(right)
    left_low, left_high = left_q[len(left_q) // 4], left_q[(3 * len(left_q)) // 4]
    right_low, right_high = right_q[len(right_q) // 4], right_q[(3 * len(right_q)) // 4]
    overlap = min(left_high, right_high) >= max(left_low, right_low)
    left_median = left_q[len(left_q) // 2]
    right_median = right_q[len(right_q) // 2]
    if left_median == 0 or right_median == 0:
        ratio = ""
    else:
        ratio = f" Median ratio {max(left_median, right_median) / min(left_median, right_median):.3g}."
    if overlap:
        return "Interquartile ranges overlap." + ratio
    return "Interquartile ranges do not overlap." + ratio


def _ucum_by_code(store) -> dict[str, list]:
    found = defaultdict(list)
    for (vocabulary_id, concept_code), concepts in store._by_vocab_code.items():
        if vocabulary_id == "UCUM":
            found[concept_code].extend(concepts)
    return found


def _current_standard_units(concepts: list) -> list:
    return [concept for concept in concepts if concept.domain_id == "Unit" and concept.is_standard(AS_OF_DATE)]


def unit_review(rows: list[dict], store) -> tuple[list[dict], dict]:
    by_code = _ucum_by_code(store)
    counts = Counter((row["hospital"], row["unit"]) for row in rows)
    code_units = defaultdict(set)
    for row in rows:
        if row["code"] and row["unit"]:
            code_units[row["code"]].add(row["unit"])
    both_billion = sorted(code for code, units in code_units.items() if "10^9/L" in units and "109/L" in units)
    both_trillion = sorted(code for code, units in code_units.items() if "10^12/L" in units and "1012/L" in units)

    lookups = {
        "10^9/L": ["10*9/L"],
        "10^12/L": ["10*12/L"],
        "seg": ["s"],
        "mmHg": ["mm[Hg]"],
        "fl": ["fL"],
        "g/dl": ["g/dL"],
        "109/L": ["10*9/L", "109/L"],
        "1012/L": ["10*12/L", "1012/L"],
        "U/L": ["U/L", "[iU]/L", "[IU]/L", "[IU]/mL"],
        "mEq/L": ["meq/L", "mEq/L", "meq/l"],
        "mL/min/1,73m2": ["mL/min/{1.73_m2}"],
        "ml/min/1,73m2": ["mL/min/{1.73_m2}"],
        "mOsm/kg": ["mosm/kg", "mOsm/kg"],
        "Cèls/µL": ["{cells}/uL", "10*6/L", "/uL"],
        "*": ["*"],
    }
    name_queries = {
        "mEq/L": ["milliequivalent", "meq"],
        "U/L": ["international unit", "enzyme unit", "catalytic"],
        "mL/min/1,73m2": ["1.73"],
        "ml/min/1,73m2": ["1.73"],
        "Cèls/µL": ["microliter", "microlitre"],
        "109/L": ["10*9"],
        "1012/L": ["10*12"],
    }
    decisions = {
        "10^9/L": "proposed_notation_mapping",
        "10^12/L": "proposed_notation_mapping",
        "seg": "proposed_abbreviation_mapping",
        "mmHg": "proposed_notation_mapping",
        "fl": "proposed_case_mapping",
        "g/dl": "proposed_case_mapping",
        "mOsm/kg": "proposed_case_mapping",
        "109/L": "context_notation_requires_review",
        "1012/L": "context_notation_requires_review",
        "mL/min/1,73m2": "notation_requires_review",
        "ml/min/1,73m2": "notation_requires_review",
        "U/L": "unresolved_meaning",
        "mEq/L": "unresolved_no_ucum_code",
        "Cèls/µL": "unresolved_no_ucum_code",
        "*": "unresolved_not_a_unit",
    }
    evidence = {
        "10^9/L": "The source writes the exponent with a caret. UCUM writes the same power with an asterisk. The numeric result is unchanged.",
        "10^12/L": "The source writes the exponent with a caret. UCUM writes the same power with an asterisk. The numeric result is unchanged.",
        "seg": "seg is the Spanish and Catalan abbreviation of seconds, and prothrombin descriptions say Temps. The UCUM second does not change the number.",
        "mmHg": "mmHg and mm[Hg] are the same millimetre-of-mercury notation. The numeric result is unchanged.",
        "fl": "fl and fL differ only by letter case. UCUM is case-sensitive, so this is an explicit proposal rather than an exact code match.",
        "g/dl": "g/dl and g/dL differ only by letter case.",
        "mOsm/kg": "mOsm/kg and the indexed UCUM code differ by letter case. Included because the same case difference was asked about.",
        "109/L": f"The digits alone are not read as a power of ten. The same local codes also store 10^9/L: {', '.join(both_billion)}.",
        "1012/L": f"The digits alone are not read as a power of ten. The same local codes also store 10^12/L: {', '.join(both_trillion)}.",
        "U/L": "U/L was not assumed to mean international units. Every requested UCUM code is listed and none is selected.",
        "mEq/L": "No current UCUM concept_code matched the searched spellings. mmol/L is not used, because that would be a quantity equivalence.",
        "mL/min/1,73m2": "The source uses a decimal comma and no braces. The searched UCUM code uses a point and braces. The number would not change, and the proposal stays under review.",
        "ml/min/1,73m2": "Same notation question as mL/min/1,73m2, with a lowercase L in the source.",
        "Cèls/µL": "Searched cell and microlitre spellings. No code is selected.",
        "*": "The asterisk is not a unit.",
    }
    review = []
    for unit, candidates in lookups.items():
        found = []
        for candidate in candidates:
            standards = _current_standard_units(by_code.get(candidate, []))
            found.extend(standards)
        name_hits = []
        for concept_list in by_code.values():
            for concept in concept_list:
                folded = _norm_name(concept.concept_name + " " + concept.concept_code)
                if any(query in folded for query in name_queries.get(unit, [])):
                    if concept.is_standard(AS_OF_DATE) and concept.domain_id == "Unit":
                        name_hits.append(concept)
        unique = []
        for concept in found + name_hits:
            if concept.concept_id not in {item.concept_id for item in unique}:
                unique.append(concept)
        selected = unique[0] if len(found) == 1 else None
        if unit in {"U/L", "mEq/L", "Cèls/µL", "*", "109/L", "1012/L"}:
            selected = None
        for hospital in ("Hospital 1", "Hospital 2", "Hospital 3"):
            review.append({
                "source_unit": unit,
                "hospital": hospital,
                "row_count": counts.get((hospital, unit), 0),
                "candidate_ucum_code": "" if selected is None else selected.concept_code,
                "candidate_concept_id": "" if selected is None else selected.concept_id,
                "candidate_concept_name": "" if selected is None else selected.concept_name,
                "standard_status": "" if selected is None else selected.standard_concept,
                "validity": "" if selected is None else "current",
                "mapping_evidence": evidence[unit] + _candidate_list(unique),
                "conversion_required": "no" if selected is not None else "not_applicable",
                "proposed_decision": decisions[unit] if counts.get((hospital, unit), 0) else "not_present",
            })
    present = [row for row in review if row["row_count"]]
    exact_rows = 0
    proposed_rows = 0
    for (hospital, unit), count in counts.items():
        standards = _current_standard_units(by_code.get(unit, []))
        if len(standards) == 1 and standards[0].concept_code == unit:
            exact_rows += count
        elif any(row["source_unit"] == unit and row["hospital"] == hospital and row["proposed_decision"] in {
            "proposed_notation_mapping", "proposed_case_mapping", "proposed_abbreviation_mapping",
            "context_notation_requires_review", "notation_requires_review",
        } for row in present):
            proposed_rows += count
    summary = {
        "lab_rows": sum(counts.values()),
        "exact_unit_rows": exact_rows,
        "proposed_extra_rows": proposed_rows,
        "missing_unit_rows": sum(count for (_hospital, unit), count in counts.items() if unit == ""),
    }
    return review, summary


def _candidate_list(concepts: list) -> str:
    if not concepts:
        return " No current standard Unit concept was selected."
    shown = "; ".join(f"{concept.concept_code} concept_id {concept.concept_id} {concept.concept_name}" for concept in concepts[:8])
    return " Candidates found: " + shown + "."


def range_review(rows: list[dict]) -> tuple[dict, list[dict]]:
    summary = Counter()
    contingency = Counter()
    for row in rows:
        if row["hospital"] != "Hospital 1":
            continue
        text = row["range_text"]
        flag = row["flag_text"] or "(empty)"
        if not text:
            summary["empty"] += 1
            contingency[(flag, "empty_range")] += 1
            continue
        match = RANGE_PAIR.fullmatch(text)
        if not match:
            summary["unparsed"] += 1
            contingency[(flag, "unparsed_range")] += 1
            continue
        low_text, high_text = match.group(1), match.group(2)
        try:
            low = Decimal(low_text)
            high = Decimal(high_text)
        except InvalidOperation:
            summary["non_numeric"] += 1
            contingency[(flag, "unparsed_range")] += 1
            continue
        if not low.is_finite() or not high.is_finite():
            summary["non_finite"] += 1
            continue
        summary["parsed_pair"] += 1
        if low_text != format(low, "f"):
            summary["precision_rewritten"] += 1
        if low > high:
            summary["lower_above_upper"] += 1
            contingency[(flag, "invalid_order")] += 1
            continue
        if low == high:
            summary["equal_limits"] += 1
        kind = classify_result(row["result"])
        if kind not in {"numeric_integer", "numeric_decimal_point"}:
            summary["result_not_numeric"] += 1
            contingency[(flag, "unknown_result")] += 1
            continue
        value = Decimal(row["result"])
        if value < low:
            position = "below_range"
        elif value > high:
            position = "above_range"
        else:
            position = "within_range"
        summary[position] += 1
        contingency[(flag, position)] += 1
    positions = ["below_range", "within_range", "above_range", "invalid_order", "empty_range", "unparsed_range", "unknown_result"]
    flags = ["(empty)", "A", "AA", "B", "BB"]
    table = []
    for flag in flags:
        record = {"flag": flag}
        for position in positions:
            record[position] = contingency[(flag, position)]
        table.append(record)
    return dict(summary), table


def coverage(rows: list[dict], h1_review: list[dict], crosswalk: list[dict], store) -> list[dict]:
    h2_rows = [row for row in rows if row["hospital"] == "Hospital 2"]
    loinc_ok = set()
    for code in sorted({row["code"] for row in h2_rows}):
        analysis = analyze_code(store, "LOINC", code, "Measurement")
        verified = [concept for concept in analysis["verified"] if concept.domain_id == "Measurement"]
        if analysis["disposition"] == "SINGLE_MEASUREMENT_TARGET" and len(verified) == 1:
            loinc_ok.add(code)
    supported = {item["local_code"] for item in h1_review if item["proposed_decision"] == "supported_mapping"}
    probable = {item["local_code"] for item in h1_review if item["proposed_decision"] == "probable_mapping_requires_review"}
    provisional = {item["local_code"] for item in crosswalk if item["proposed_decision"] == "provisional_crosswalk_requires_review"}
    # Hospital 3 is not added to Hospital 1 or to LOINC. A shared local code is not coverage.
    scenarios = {
        "official_loinc": lambda row: row["hospital"] == "Hospital 2" and row["code"] in loinc_ok,
        "supported_h1_text_match": lambda row: row["hospital"] == "Hospital 1" and row["code"] in supported,
        "potential_h1_probable_not_confirmed": lambda row: row["hospital"] == "Hospital 1" and row["code"] in probable,
        "hypothetical_h3_crosswalk_only": lambda row: row["hospital"] == "Hospital 3" and row["code"] in provisional,
    }
    report = []
    for name, predicate in scenarios.items():
        mapped_rows = [row for row in rows if predicate(row)]
        by_hospital = Counter(row["hospital"] for row in mapped_rows)
        codes = {(row["hospital"], row["code"]) for row in mapped_rows}
        report.append({
            "scenario": name,
            "original_records": len(rows),
            "standard_mapped_records": len(mapped_rows),
            "unmapped_records": len(rows) - len(mapped_rows),
            "coverage_percent": f"{100 * len(mapped_rows) / len(rows):.2f}",
            "hospital_1": by_hospital["Hospital 1"],
            "hospital_2": by_hospital["Hospital 2"],
            "hospital_3": by_hospital["Hospital 3"],
            "distinct_source_codes": len(codes),
        })
    if len(loinc_ok) != 97:
        raise RuntimeError(f"Expected 97 verified LOINC codes, found {len(loinc_ok)}.")
    return report


def _write(name: str, records: list[dict]) -> None:
    EXPLORATION.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(records).to_csv(EXPLORATION / name, index=False)


def _md_table(records: list[dict], columns: list[str]) -> list[str]:
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
    for record in records:
        values = [str(record[column]).replace("|", "/").replace("\n", " ") for column in columns]
        lines.append("| " + " | ".join(values) + " |")
    return lines


def write_report(h1_review, crosswalk, unit_rows, unit_summary, range_summary, contingency, coverage_rows) -> None:
    decisions = Counter(item["proposed_decision"] for item in h1_review)
    supported_rows = sum(item["row_count"] for item in h1_review if item["proposed_decision"] == "supported_mapping")
    probable_rows = sum(item["row_count"] for item in h1_review if item["proposed_decision"] == "probable_mapping_requires_review")
    mismatch = [item for item in crosswalk if item["proposed_decision"] == "do_not_crosswalk_unit_mismatch"]
    frequent = sorted(h1_review, key=lambda item: -item["row_count"])[:15]
    lines = [
        "## 9. Revisión semántica previa al STTM",
        "",
        "Esta sección sigue a la revisión del informe estructural. No crea la hoja MEASUREMENT, no genera `MEASUREMENT.csv` y no aprueba ningún candidato. Los concept_id salen del paquete Athena.",
        "",
        "### 9.1 Códigos locales del Hospital 1",
        "",
        "Las descripciones se reparan solo en la copia de trabajo. El CSV original no se modifica. Una coincidencia exacta entre la descripción reparada y un nombre o sinónimo vigente, estándar y del dominio Measurement, sin añadir muestra ni método, se clasifica como `supported_mapping`. Una traducción o una abreviatura con un único concepto general se clasifica como `probable_mapping_requires_review`.",
        "",
        f"Códigos: {len(h1_review)}. Filas: {sum(item['row_count'] for item in h1_review)}.",
        "",
    ]
    for decision, count in sorted(decisions.items()):
        rows = sum(item["row_count"] for item in h1_review if item["proposed_decision"] == decision)
        lines.append(f"- {decision}: {count} códigos, {rows} filas.")
    lines.extend([
        "",
        f"Las filas supported suman {supported_rows}. Las filas probable suman {probable_rows} y no entran en la cobertura del escenario B.",
        "",
        "Códigos con más filas:",
        "",
    ])
    lines.extend(_md_table(frequent, [
        "local_code", "row_count", "normalized_description", "clinical_meaning",
        "candidate_concept_id", "candidate_concept_name", "proposed_decision",
    ]))
    lines.extend([
        "",
        "El detalle de los 119 códigos está en `data/exploration/h1_lab_mapping_review.csv`.",
        "",
        "### 9.2 Hospital 3",
        "",
        f"Códigos compartidos con Hospital 1: {sum(1 for item in crosswalk if item['code_group'] == 'shared')}. Códigos solo de Hospital 3: {sum(1 for item in crosswalk if item['code_group'] == 'hospital_3_only')}.",
        "",
    ])
    if mismatch:
        lines.append(
            "El código compartido con distinto conjunto de unidades es "
            + ", ".join(f"{item['local_code']} (Hospital 1: {item['h1_units']}; Hospital 3: {item['h3_units']})" for item in mismatch)
            + ". No se propone cruce para ese código."
        )
    else:
        lines.append("Ningún código compartido tiene un conjunto de unidades distinto.")
    lines.extend([
        "",
        "Un cruce provisional exige el mismo texto de unidad y un único candidato en Hospital 1. La distribución numérica se describe y no confirma la identidad clínica. Si Hospital 1 no tiene candidato, el código compartido no se cuenta como mapeado. Los 65 códigos sin pareja quedan en `insufficient_information`.",
        "",
        "### 9.3 Unidades",
        "",
        f"Filas de laboratorio: {unit_summary['lab_rows']}. Filas con un concept_code UCUM exacto, estándar y vigente: {unit_summary['exact_unit_rows']}. Filas cuya unidad tiene una equivalencia propuesta, todavía sin aprobar: {unit_summary['proposed_extra_rows']}. Filas sin unidad: {unit_summary['missing_unit_rows']}.",
        "",
        "No se convierte ninguna cantidad. `109/L` y `1012/L` no se leen como potencias a partir de los dígitos. La evidencia adicional es que los mismos códigos locales guardan también `10^9/L` o `10^12/L`. `U/L` no se iguala a unidad internacional. `mEq/L` no se cambia a `mmol/L`.",
        "",
        "### 9.4 Rangos e indicadores",
        "",
        f"Pares analizados: {range_summary.get('parsed_pair', 0)}. Rangos vacíos: {range_summary.get('empty', 0)}. No analizados: {range_summary.get('unparsed', 0)}. Límites no numéricos: {range_summary.get('non_numeric', 0)}. Límite inferior mayor que el superior: {range_summary.get('lower_above_upper', 0)}. Límites iguales: {range_summary.get('equal_limits', 0)}. Precisión reescrita: {range_summary.get('precision_rewritten', 0)}.",
        "",
        "La posición usa los límites inclusivos y el texto decimal original, leído con Decimal. En esta tabla, A y AA quedan por encima del rango y B y BB por debajo. Esa coincidencia no asigna un concepto: `Normalidad` sigue solo en el linaje.",
        "",
    ])
    lines.extend(_md_table(contingency, list(contingency[0].keys())))
    lines.extend([
        "",
        "### 9.5 Cobertura estimada",
        "",
        "La cobertura oficial es solo el LOINC de Hospital 2. El texto supported de Hospital 1 y las propuestas probable se cuentan aparte. El cruce de Hospital 3 se cuenta solo, y no se suma al LOINC ni al Hospital 1. No es cobertura confirmada.",
        "",
    ])
    lines.extend(_md_table(coverage_rows, list(coverage_rows[0].keys())))
    lines.extend([
        "",
        "### 9.6 Propuesta de campos",
        "",
        "Estas decisiones quedan recogidas para el futuro STTM. Aún no se implementan.",
        "",
        "| Campo | Propuesta |",
        "| --- | --- |",
        "| measurement_id | Identificador nuevo, ordenado por hospital, fila fuente y concepto de destino, desde 1. |",
        "| person_id | El mismo identificador de PERSON. |",
        "| measurement_concept_id | Destino estándar verificado. 0 cuando la prueba de laboratorio no se puede mapear con seguridad. |",
        "| measurement_date | Fecha de extracción original. |",
        "| measurement_datetime | Fecha y hora cuando hay hora, incluida 00:00:00 si consta. Vacío si no hay hora. |",
        "| measurement_time | Vacío. La hora queda en measurement_datetime. |",
        "| measurement_type_concept_id | 0. |",
        "| operator_concept_id | Vacío. En estos archivos el resultado es un número exacto. |",
        "| value_as_number | El resultado numérico, sin cambiar la magnitud. |",
        "| value_as_concept_id | Vacío. Normalidad y fuera_de_rango se quedan en el linaje. |",
        "| unit_concept_id | UCUM exacto cuando existe. 0 si hay unidad y no hay mapa seguro. Vacío si no hay unidad. |",
        "| range_low | Límite inferior solo si los dos límites se leen y el inferior no supera al superior. |",
        "| range_high | Límite superior de ese mismo par. |",
        "| provider_id | Vacío. |",
        "| visit_occurrence_id | El episodio. |",
        "| visit_detail_id | Vacío. |",
        "| measurement_source_value | El código original. |",
        "| measurement_source_concept_id | Concepto LOINC cuando el código existe en Athena. 0 para un código local sin concepto fuente. Un mapeo manual no se copia aquí. |",
        "| unit_source_value | El texto original de la unidad. |",
        "| unit_source_concept_id | El concepto UCUM cuando el código coincide exactamente. 0 si hay texto y no coincide. Vacío si no hay unidad. |",
        "| value_source_value | El resultado original. |",
        "| measurement_event_id | Vacío. |",
        "| meas_event_field_concept_id | Vacío. |",
        "",
        "Se conservan las 12218 filas, los duplicados exactos, las mediciones posteriores a la muerte y los identificadores de petición en el linaje. No se repite EVENT_AFTER_DEATH. Los diagnósticos con destino Measurement siguen solo en `diagnosis_lineage.csv`.",
        "",
    ])
    current = REPORT.read_text(encoding="utf-8")
    if MARKER in current:
        current = current.split(MARKER)[0].rstrip() + "\n"
    REPORT.write_text(current.rstrip() + "\n" + "\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    _self_check_repair()
    rules = mapping_rules()
    print(f"Mapping rules: {len(rules)}", flush=True)
    rows = read_lab_rows()
    print("Opening the existing vocabulary index for LOINC and UCUM", flush=True)
    store = open_lab_index(rows)
    print("Searching Measurement concept names and synonyms", flush=True)
    concepts, synonyms, phrase_hits = collect_candidates(rules)
    h1_review = hospital1_review(rows, concepts, synonyms, phrase_hits)
    crosswalk = crosswalk_review(rows, h1_review)
    units, unit_summary = unit_review(rows, store)
    range_summary, contingency = range_review(rows)
    coverage_rows = coverage(rows, h1_review, crosswalk, store)
    _write("h1_lab_mapping_review.csv", h1_review)
    _write("h3_lab_crosswalk_review.csv", crosswalk)
    _write("unit_mapping_review.csv", units)
    _write("measurement_range_flag_contingency.csv", contingency)
    write_report(h1_review, crosswalk, units, unit_summary, range_summary, contingency, coverage_rows)
    print("Decisions:", Counter(item["proposed_decision"] for item in h1_review), flush=True)
    print("Unit summary:", unit_summary, flush=True)
    print("Range summary:", range_summary, flush=True)
    for item in coverage_rows:
        print(item, flush=True)
    print("Review files written. MEASUREMENT was not implemented.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
