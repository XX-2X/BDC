# BDC_OMOP technical report

## VISIT_OCCURRENCE

Source episodes are assumed to represent one visit each. The original episode identifier is kept as `visit_occurrence_id`. Episode identifiers are integers, unique inside each hospital, and not shared across hospitals.

`visit_start_date` is the earliest date among the included clinical events. `visit_end_date` is the latest of those dates. Included events are diagnoses, laboratory tests, vital signs, and prescription start dates. Prescription end dates are excluded because treatment may continue after discharge.

These dates are not a confirmed admission or discharge. Event clock times are not stored as visit start or end datetimes. The visit category and the visit type are unknown, so both concept fields are 0. Admitted-from and discharged-to are unknown and are left null, not 0.

Some source events are dated after the recorded death. Those episodes are kept. The ETL writes a warning for each affected event, and one warning per episode when the visit starts or ends after death. A span or a consecutive gap longer than 30 days is also a warning. Thirty days is a project review flag, not an OMOP rule. Hospital 3 episode 1006738901, person 275, runs from 2020-03-21 to 2021-11-09 (598 days) and is kept.

The derived visit dates represent the observed clinical event interval, not the actual hospital length of stay.

Every included source row is counted. A row without a date is not used to derive a visit date and is recorded as `EVENT_WITHOUT_DATE`. The current files have no such rows (44,948 read, 44,948 dated). If an episode had rows but no usable date, the ETL would stop and would not invent a date or drop the episode.

Expected row and warning counts are regression tests for this dataset. A difference is reported and does not, by itself, block export. Structural checks still stop the export. Changing the 30-day review flag therefore does not become a CDM integrity error.

## CONDITION_OCCURRENCE

The three hospitals do not use one terminology. Hospital 1 and Hospital 3 record ICD-9-CM and ICD-10-CM. Hospital 2 records SNOMED CT, ICD-10-CM, and ICD-9-CM. The original terminology text selects the Athena vocabulary used to find `condition_source_concept_id`: ICD9CM, ICD10CM, or SNOMED. The source code is kept as text in `condition_source_value`.

A source concept is the vocabulary row for that code. It is often non-standard. `condition_concept_id` is a current standard concept in the Condition domain reached by a current `Maps to` relationship, or the source concept itself when that concept is already standard and has no `Maps to`. `Maps to value` is kept in the lineage and is not used as `condition_concept_id`. When one source concept has several standard Condition targets, every target becomes its own row. When a mapping also has targets in other domains, only the Condition targets are loaded here. The other targets stay in `diagnosis_lineage.csv`.

A current source concept in the Condition domain with no standard target is still loaded. Its `condition_concept_id` is 0. Zero means the concept is unknown. It is not a standard clinical concept. A code that is not in the Athena package is not loaded. A code whose source concepts do not share the same targets is not loaded, because the ETL does not choose one source concept id when the candidates disagree. When several current source concepts share the same targets, the lowest `concept_id` is stored and the other ids stay in the lineage.

Records whose destination domain is not Condition stay out of this table. They are outside the scope of CONDITION_OCCURRENCE, and they are not treated as data-quality errors. The lineage still contains all 13,415 source rows.

Some Hospital 2 descriptions do not match the official concept name. One description matches a different concept name and is not a close wording of this code. That row keeps the official code mapping and is flagged as `DIAGNOSIS_DESCRIPTION_MISMATCH`. The flag is a possible source inconsistency, not a confirmed clinical contradiction. Thirty-five Hospital 2 groups share a patient, episode, code, and time but not the description. Those rows are kept.

The source files do not say whether a diagnosis came from an EHR, a claim, or a registry. `condition_type_concept_id` is required, so it is 0. Those provenance concepts are not assigned. `condition_status_concept_id` stays null. Hospital 1 `Tipo_diagnostico` (P or S) is copied to `condition_status_source_value` and is not translated. The recorded diagnosis date is `condition_start_date`. A clock time is stored only when the source has one. End dates are null. Rows dated after death are kept. Possible duplicate rows are kept.

`condition_occurrence_id` is a new integer. Included rows are ordered by hospital, source row, and target concept id, then numbered from 1. The original diagnosis id is not reused. `diagnosis_lineage.csv` links each source row to its targets, including `Maps to value` and any target concept id that is absent from CONCEPT.csv. For the diagnosis codes in this project, no `Maps to` target was absent beside a valid target. The one absent target in the wider vocabulary check is Nebraska Lexicon 393077003 (concept_id 3155693, Procedure, invalid reason D) mapping to concept_id 4155650. That concept_id match is not an approved source mapping, and the concept has no second valid target to keep.

Coverage is limited by the vocabulary and by the project scope. Codes outside Condition are traceable but not loaded. Unmapped Condition codes use concept 0. Dose, route, and frequency are not part of this table. The 30-day visit review flag is unrelated to these mappings.

## MEASUREMENT

MEASUREMENT contains one row for every laboratory result. The three hospitals contribute 4,292, 4,050, and 3,876 rows, 12,218 in total. Vital signs are not included. Diagnosis codes whose Athena target is in the Measurement domain stay in `diagnosis_lineage.csv` and are not copied here. Rows are kept when the test is unmapped, the unit is missing, the row is an exact duplicate, or the date is after death.

Hospital 2 uses LOINC. All 97 codes have one current standard Measurement target, so all 4,050 rows receive that target. `measurement_source_concept_id` is the LOINC concept. A manual target is never copied into that field.

Hospital 1 uses local codes and Catalan or Spanish names. The ETL does not search concept names. It reads `documentation/mappings/laboratory_test_mapping.csv`. The dictionary status is closed: `equivalent_mapping`, `broader_mapping`, or `unmapped`. A row with `pending_chatgpt_review` is not loaded. Eighty Hospital 1 codes are approved and cover 3,423 rows. Of those, 3,278 rows are equivalent mappings and 145 rows are broader mappings. The broader rows keep the analyte and record the lost detail: specimen, neonate, serum, or standard versus actual bicarbonate. Where the source states arterial or venous blood and a current standard concept states that specimen without adding a method, that concept is used. LUC is large unstained cells. Non-segmented neutrophils are band neutrophils. No serum D-dimer concept and no neonatal platelet-distribution concept were verified, so those codes stay broader. The other 869 Hospital 1 rows stay at `measurement_concept_id` 0. That set includes ambiguous codes, codes with no general concept, and four probable codes that were rejected: arterial pCO2, because the candidate did not say partial pressure; CHCM, because the candidate was total hemoglobin; and calculated GFR, because the description is truncated and the unit is not mapped.

Hospital 3 has local codes and no analyte description. Shared codes and similar units are not treated as a crosswalk. All 3,876 rows use `measurement_concept_id` 0. An earlier coverage figure that added Hospital 3 rows on top of Hospital 1 is withdrawn. It is a hypothesis, not implemented coverage.

Implemented coverage is 7,473 of 12,218 rows (61.16 percent): 4,050 LOINC rows and 3,423 Hospital 1 rows. That count is unchanged from the previous review. Some Hospital 1 concept ids changed, and none of the 70 reviewed codes was removed. Official LOINC coverage alone is 33.15 percent. Hospital 3 adds none.

`measurement_concept_id` 0 means the standard concept is unknown. It is not a clinical concept. `measurement_type_concept_id` is 0 because the files do not say whether the result came from an EHR, a claim, or a registry. `measurement_time` is empty. A clock that is present, including 00:00:00, is stored in `measurement_datetime`.

Every result is a plain integer or decimal. `value_source_value` keeps that text. There is no operator and no categorical result. Reference ranges exist only in Hospital 1. All 4,019 populated ranges are ordered numeric pairs and become `range_low` and `range_high`. Empty ranges stay empty. No range was invented.

Two approved rules in `laboratory_unit_conversion.csv` change the magnitude of 174 Hospital 2 rows. They start from the original number. Hematocrit, concept 3009542 and LOINC 20570-8, converts 89 values from L/L to percent by multiplying by 100 and stores unit concept 8554. MCHC, concept 3003338 and LOINC 28540-3, converts 85 values from g/L to g/dL by multiplying by 0.1 and stores unit concept 8713. L/L and g/L were valid units. The conversion harmonizes those results with the units DQD expects. The original unit text and the original unit concept stay in `unit_source_value` and `unit_source_concept_id`. These 174 rows have no reference range. No other measurement, including other g/L tests, is rescaled.

The general unit dictionary still uses factor 1. An exact current UCUM code is stored in both unit fields except for the 174 converted rows (6,105 rows). Six notation differences keep the original number: `10^9/L` to `10*9/L`, `10^12/L` to `10*12/L`, `seg` to `s`, `mmHg` to `mm[Hg]`, `fl` to `fL`, and `g/dl` to `g/dL` (3,793 rows). For those six, `unit_source_concept_id` is 0. Together, 10,072 rows have a standard unit (82.44 percent), including the 174 converted rows. Present but unmapped units are 1,776 rows, including `109/L`, `1012/L`, `U/L`, `mEq/L`, the GFR units, `mOsm/kg`, `Cèls/µL`, and `*`. Missing units are 370 rows, and both unit concept fields are then empty. `109/L` is not read as a power of ten from the digits. `U/L` is not assumed to mean international units. `mEq/L` is not changed to `mmol/L`.

Hospital 1 `Normalidad` and Hospital 3 `fuera_de_rango` stay in `measurement_lineage.csv`. They are not `value_as_concept_id`. In Hospital 1, A and AA sit above the parsed range and B and BB sit below it. That pattern supports reading A as high and B as low, but it does not assign a concept. Seven results are above the range while `Normalidad` is empty. Each is a `MEASUREMENT_FLAG_RANGE_MISMATCH` warning, not a confirmed clinical error. No reference range failed the numeric check.

Hospital 2 has six exact duplicate groups, 12 rows. All are kept and flagged `MEASUREMENT_EXACT_DUPLICATE`. The 1,897 laboratory rows dated after death are kept. They are not given a second `EVENT_AFTER_DEATH` warning, because the visit checks already record those events.

`measurement_id` is a new integer. Rows are ordered by hospital, source row, and target concept, then numbered from 1. The original request id stays in the lineage. `measurement_lineage.csv` keeps the original description without character repair, the original code, result, unit, range, flag, date, and time, and the mapping evidence. It also records the original number, the original unit concept, the normalized number and unit, and the conversion rule when one of the two rules applies.

## DRUG_EXPOSURE

The ETL keeps all 8,134 medication rows and writes 8,301 `DRUG_EXPOSURE` rows. A prescription is not treated as proof that the drug was administered. `drug_type_concept_id` is 0 because the files do not say whether the row was prescribed, dispensed, or administered.

Hospital 1 and Hospital 2 use ATC. Hospital 3 uses SNOMED. The ETL reads `documentation/mappings/drug_product_mapping.csv` and `drug_route_mapping.csv`. It does not search concept names. An ATC classification concept is not used as `drug_concept_id`. A single official standard Drug target is kept. Ingredient is kept when the source does not identify a more specific product. Hospital 3 keeps Clinical Drug, Quant Clinical Drug, and Clinical Drug Form when the official map supports them.

Nineteen ATC codes are confirmed combinations of two ingredients. The ATC name and the official targets name the same pair, and the descriptions name that pair or a brand of it. No current standard concept with the dose-free combination name was found, so each of the 167 source rows becomes two exposure rows, one per ingredient. Strength and form in the description are not used to choose a clinical drug. No unreviewed multi-target code was split. There were no ambiguous drug mappings.

Of the 8,134 source rows, 7,389 have a standard Drug concept. Those rows produce 7,556 exposure rows. The other 745 source rows stay at `drug_concept_id` 0. The code was absent from the vocabulary in 386 rows (Hospital 1: 164, Hospital 2: 222). The code had no current standard Drug target in 359 rows (Hospital 1: 117, Hospital 2: 149, Hospital 3: 93). The dictionary distinguishes five outcomes. An official mapping uses a current Maps to relationship or the source concept itself when that concept is already the current standard drug. A historical official mapping keeps an inactive source concept whose official target is a current standard drug. A broader ingredient-level mapping keeps the Ingredient when the ATC code does not identify strength or form. A confirmed combination writes one row for each reviewed ingredient. An unmapped code has no standard Drug target, or the code is absent.

When the only usable source concept is historical, the official historical map is kept and flagged `DRUG_HISTORICAL_MAPPING_USED` (33, 29, and 1,055 source rows). The 1,055 Hospital 3 rows are inactive SNOMED drug concepts, with `invalid_reason` D, whose official target is a current standard drug. Example: SNOMED 134456001, source concept 4047097, is not current and maps to a current doxazosin clinical drug. The warning counts that historical source. It is not a current concept labeled as historical, and the mappings were not changed to reduce the count.

Descriptions were compared with the selected source concept and the official target for the confirmed combinations, and a brand, a translation, an abbreviation, or a difference in granularity was not treated as a contradiction. No confirmed clinical contradiction was found in that comparison, so no `DRUG_DESCRIPTION_MISMATCH` warning was emitted. That zero does not mean every description in the file was clinically verified. Unmapped and absent codes were not given a concept from the description.

Routes are not inferred from the drug name. Every current row has a route value. Hospital 1 uses local route ids, so all 3,275 rows have `route_concept_id` 0. Hospital 2 maps the reviewed Spanish text to a current standard Route concept. Intravenous infusion is mapped to Intravenous, and inhalation to Respiratory tract; the lost detail is recorded. Nebulization has no approved Route concept, so those 15 rows stay 0. Hospital 3 uses the official SNOMED Route target. Intravenous infusion (11 rows) and nebulizer administration (27 rows) have a Procedure target, so `route_concept_id` stays 0.

Hospital 1 and Hospital 2 copy the original frequency text into `sig` when it is present. Abbreviations are not expanded. Forty-two Hospital 1 rows have no frequency, so `sig` is empty. The stored text is not assumed to be the complete instruction. Hospital 3 leaves `sig` empty and keeps the SNOMED frequency code, its source concept, and its standard target in `drug_lineage.csv`.

`quantity`, `days_supply`, `refills`, `dose_unit_source_value`, `lot_number`, `stop_reason`, `provider_id`, and `visit_detail_id` are empty. `dias_tratamiento`, `DiaSumMin`, and `DiaSumMax` stay in the lineage. They are not a supply, a dose, or an end date.

The original start and end are kept, including a recorded clock of 00:00:00. No clock is invented. When either clock is missing, the start and the end are compared as dates. No end date is inferred or clipped to the visit or the death date. Every prescription start falls inside its derived visit. 654 end dates fall after the derived visit (297, 243, and 114). Those ends were already excluded from `VISIT_OCCURRENCE`. 1,380 prescription ends fall after the recorded death (552, 403, and 425). They are flagged `DRUG_END_AFTER_DEATH` only. The visit checks already record the prescription start, so there is no second `EVENT_AFTER_DEATH`.

Eighty possible-duplicate groups, 177 rows, are kept and flagged. A repeated prescription identifier is not a clinical duplicate. The source has 416 repeated prescription identifiers.

`drug_exposure_id` is a new integer. Rows are ordered by hospital, source file, source row, and target concept, then numbered from 1. PERSON, DEATH, VISIT_OCCURRENCE, CONDITION_OCCURRENCE, and MEASUREMENT are unchanged.
