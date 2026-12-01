# Initial Data Quality Dashboard assessment

This is the baseline. The checks were not rerun after the results were written, and no clinical row or vocabulary mapping was changed.

## Execution

- R 4.6.1 at C:/Program Files/R/R-4.6.1/bin/Rscript.exe.
- DataQualityDashboard 2.9.1, DatabaseConnector 8.0.0, SqlRender 1.20.0, ParallelLogger 3.5.1.
- Java 22, JDBC postgresql-42.7.3.jar.
- Database bdc_omop, CDM schema omop, results schema results, CDM version 5.4, source name BDC_OMOP.
- Check levels TABLE, FIELD, and CONCEPT. No threshold file was supplied, so the package defaults for CDM 5.4 were used.
- Started 2026-11-30 21:35:42, finished 2026-11-30 21:38:34, duration 172.9 seconds.
- JSON: documentation/dqd/dqd_results.json. It parses and contains 2384 checks.
- Table: results.dqdashboard_results, 2384 rows. The results schema had no tables before this run.
- CSV: documentation/dqd/dqd_results.csv, 2384 rows. The call inside executeDqChecks joined outputFolder to a path that already contained that folder, so the first write failed. The CSV was produced afterwards from the same JSON with writeJsonResultsToCsv. scripts/run_dqd.R now passes only the file name. The JSON was not regenerated.
- Logs: documentation/dqd/dqd_execution.log and documentation/dqd/log_DqDashboard_BDC_OMOP.txt. The 46 SQL error reports remain in documentation/dqd/errors.
- Metadata in the JSON is the loaded CDM_SOURCE row: source BDC_OMOP, cdm_version 5.4, cdm_version_concept_id 902983, vocabulary_version CDM v6.0.0.
- After the run, PERSON still has 300 rows, DEATH 40, VISIT_OCCURRENCE 1825, CONDITION_OCCURRENCE 10580, MEASUREMENT 12218, and DRUG_EXPOSURE 8301.

## Official overview

The JSON overview pass percentage is 96.85%. Its denominator is all 2384 checks. The dashboard presents the same run differently, and both views are kept.

| Result | Checks |
| --- | ---: |
| Total | 2384 |
| Passed in the official overview | 2309 |
| Threshold failed | 75 |
| Execution error | 46 |
| Official pass percentage | 96.85% |
| Official fail percentage | 3.15% |

The official passed count is total minus threshold failures. It includes 1451 not-applicable checks and the 46 execution errors. Those 46 errors are not clinical quality failures.

Split of the same 2384 checks:

| Status | Checks |
| --- | ---: |
| Evaluated and passed | 812 |
| Not applicable | 1451 |
| Threshold failed | 75 |
| Execution error | 46 |

By category, using the official totals. The passed and failed figures below are the overview counts. The remainder of each category is not applicable or an execution error.

| Category | Total | Official failed | Evaluated and passed |
| --- | ---: | ---: | ---: |
| Conformance | 1069 | 1 | 556 |
| Completeness | 502 | 17 | 152 |
| Plausibility | 813 | 57 | 104 |

By level:

| Level | Evaluated and passed | Threshold failed | Not applicable | Execution error |
| --- | ---: | ---: | ---: | ---: |
| TABLE | 41 | 6 | 1 | 2 |
| FIELD | 742 | 32 | 1044 | 44 |
| CONCEPT | 29 | 37 | 406 | 0 |

The only conformance failure is DRUG_STRENGTH.ingredient_concept_id, 3587 of 2966568 rows (0.12%), threshold 0%. It is a vocabulary-table finding, not one of the six clinical tables. Every threshold failure in the six clinical tables is completeness or plausibility.

## Execution errors

All 46 errors query results.cohort or results.cohort_definition. Those tables are not part of this CDM load, and they were not created. The messages are missing-relation errors. They are preserved under documentation/dqd/errors. They are a technical gap in the cohort checks, not a failed quality result for the clinical data.

## Empty and out-of-scope tables

These failures come from tables the ETL did not populate. They are listed apart from the six clinical tables.

| Table | Check | Violating rows | Denominator | Threshold | Status |
| --- | --- | ---: | ---: | ---: | --- |
| OBSERVATION_PERIOD | measurePersonCompleteness | 300 | 300 | 0% | Fail. The table is empty because observation periods were not derived. |
| PROCEDURE_OCCURRENCE | measurePersonCompleteness | 300 | 300 | 95% | Fail. No procedure ETL. |
| OBSERVATION | measurePersonCompleteness | 300 | 300 | 95% | Fail. No observation ETL. |
| DRUG_ERA | measurePersonCompleteness | 300 | 300 | 95% | Fail. Eras were not built. |
| CONDITION_ERA | measurePersonCompleteness | 300 | 300 | 95% | Fail. Eras were not built. |
| CONDITION_ERA | measureConditionEraCompleteness | 299 | 299 | 0% | Fail. Eras were not built. |
| DRUG_STRENGTH | fkClass on ingredient_concept_id | 3587 | 2966568 | 0% | Fail. Vocabulary table. |

PROVIDER, CARE_SITE, and LOCATION are empty and did not add a threshold failure beyond the table-presence checks, which passed because the tables exist.

## Selected findings in the six clinical tables

No clinical correction was made from these results.

### 1. Gender is not a standard concept

- Check: standardConceptRecordCompleteness. Field completeness of a standard concept. Completeness, FIELD.
- Table and field: PERSON.gender_concept_id.
- Violating rows: 300. Denominator: 300. Percentage: 100%.
- Official threshold: 5%. Result: fail.
- The database has gender_concept_id 0 on all 300 persons. gender_source_value is missing for 200, "1" for 33, and "2" for 67. Those source codes were not mapped to a standard gender concept.
- Classification: expected information limitation.
- The same gap explains the 32 failed plausibleGender checks and the 2 failed plausibleGenderUseDescendants checks on CONDITION_OCCURRENCE. Each of those checks has threshold 5% or 2% and a violating percentage of 100% within its concept. The largest is concept 198803, Benign prostatic hyperplasia, 51 of 51 rows. All 51 rows belong to a person whose gender_concept_id is 0, so DQD cannot see a male or female patient. This is not evidence that the ETL assigned the wrong sex.

### 2. Visit category and type are unknown

- Check: standardConceptRecordCompleteness. Completeness, FIELD.
- Table and field: VISIT_OCCURRENCE.visit_concept_id. The same check fails for visit_type_concept_id with the same counts.
- Violating rows: 1825. Denominator: 1825. Percentage: 100%.
- Official threshold: 0%. Result: fail.
- The source hospitals do not identify a visit category or a visit type. Both fields were left at concept_id 0.
- Classification: expected information limitation.

### 3. Measurements without a standard concept

- Check: standardConceptRecordCompleteness. Completeness, FIELD.
- Table and field: MEASUREMENT.measurement_concept_id.
- Violating rows: 4745. Denominator: 12218. Percentage: 38.84%.
- Official threshold: 5%. Result: fail.
- These are the measurement rows whose source code has no approved standard Measurement concept. Hospital 3 codes were not crosswalked from another hospital, and Hospital 1 local codes without an Athena target stayed at 0. The rows were kept.
- Classification: vocabulary or mapping limitation.

### 4. Laboratory results more than 60 days after death

- Check: plausibleBeforeDeath. Plausibility, FIELD.
- Table and field: MEASUREMENT.measurement_date. measurement_datetime has the same 1897 violating rows.
- Violating rows: 1897. Denominator: 1947. Percentage: 97.43%.
- Official threshold: 1%. Result: fail.
- The check counts a date more than 60 days after the recorded death date, among measurements of people who have a death row. A direct query of the loaded tables returns the same 1897 rows. All 1897 are also later than the death date itself. The ETL kept every laboratory row dated after death.
- Classification: inherited source data issue, retained by the approved ETL rule.

### 5. Hematocrit unit is liter per liter, not percent

- Check: plausibleUnitConceptIds, concept_id 3009542, Hematocrit [Volume Fraction] of Blood by calculation. Plausibility, CONCEPT.
- Table and field: MEASUREMENT.unit_concept_id for that measurement concept.
- Violating rows: 89. Denominator: 89. Percentage: 100%.
- Official threshold: 5%. The plausible unit in this check is concept 8554, percent. Result: fail.
- All 89 rows use unit_concept_id 44777604, liter per liter, and the source unit text is L/L. The approved mapping kept the source unit and did not convert a volume fraction to percent.
- Classification: vocabulary or mapping limitation.
- The companion check for concept 3003338, MCHC, fails for the same reason: 85 of 85 rows use gram per liter, concept 8636, from source unit g/L. The check allows g/dL or mmol/L. No conversion was approved.

## Other in-scope threshold failures

These use the same causes as the five findings above or the approved decision to leave a type concept at 0.

| Table | Check | Field | Violating rows | Denominator | Percentage | Threshold |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| CONDITION_OCCURRENCE | standardConceptRecordCompleteness | condition_type_concept_id | 10580 | 10580 | 100% | 0% |
| DRUG_EXPOSURE | standardConceptRecordCompleteness | drug_type_concept_id | 8301 | 8301 | 100% | 0% |
| MEASUREMENT | standardConceptRecordCompleteness | measurement_type_concept_id | 12218 | 12218 | 100% | 0% |
| DRUG_EXPOSURE | standardConceptRecordCompleteness | drug_concept_id | 745 | 8301 | 8.97% | 5% |
| MEASUREMENT | standardConceptRecordCompleteness | unit_concept_id | 1776 | 11848 | 14.99% | 5% |
| MEASUREMENT | sourceConceptRecordCompleteness | measurement_source_concept_id | 8168 | 12218 | 66.85% | 10% |
| MEASUREMENT | sourceValueCompleteness | measurement_source_value | 151 | 281 | 53.74% | 10% |
| CONDITION_OCCURRENCE | plausibleBeforeDeath | condition_start_date | 1045 | 2616 | 39.95% | 1% |
| DRUG_EXPOSURE | plausibleBeforeDeath | drug_exposure_start_date | 1392 | 1443 | 96.47% | 1% |
| VISIT_OCCURRENCE | plausibleBeforeDeath | visit_start_date | 120 | 347 | 34.58% | 1% |

The type-concept failures are the approved decision to keep type_concept_id at 0 rather than assign EHR, claim, or registry. The 745 unmapped drug rows are source codes without an approved Drug target. The 1776 unit rows are present source units that were not mapped. The after-death date checks use the 60-day rule. For conditions, 1136 rows are any day after death and 1045 are more than 60 days after death, which matches the DQD count.

plausibleDuringLife repeats plausibleBeforeDeath. The package warned that plausibleDuringLife, plausibleTemporalAfter, and plausibleGender have been reimplemented by the newer checks. Both the old and the new checks are in this baseline.

## Dashboard

`viewDqDashboard` opened the baseline JSON at http://127.0.0.1:8765. The page identifies DataQualityDashboard 2.9.1 and the run of 2026-11-30 21:35:42. Its summary table counts an execution error as a failure and a not-applicable check as a pass:

| Category | Pass | Fail | Total | Pass percentage |
| --- | ---: | ---: | ---: | ---: |
| Plausibility | 752 | 61 | 813 | 92% |
| Conformance | 1037 | 32 | 1069 | 97% |
| Completeness | 474 | 28 | 502 | 94% |
| Total | 2263 | 121 | 2384 | 95% |

The page also states that 1451 of the 2263 passed checks are not applicable, that 46 of the 121 failed checks are SQL errors, and that the pass percentage corrected for not-applicable checks and errors is 92% (812/887). The 887 denominator is the 812 evaluated passes plus the 75 threshold failures. The category summary is in documentation/dqd/dashboard_categories.png. The rightmost percentage digits are clipped by the page width. The visible total is 2263 passed, 121 failed, 2384 checks, and 95%.

scripts/view_dqd.R opens the same JSON. The path is absolute because the Shiny app does not keep the project directory:

```
C:/Program Files/R/R-4.6.1/bin/Rscript.exe scripts/view_dqd.R
```

Run it from the project root. It calls DataQualityDashboard::viewDqDashboard and does not connect to PostgreSQL or rerun the checks.

## What was not done

No threshold was changed. No check was removed. OBSERVATION_PERIOD was not filled. Clinical records and mappings were not edited. The baseline JSON was not overwritten.
