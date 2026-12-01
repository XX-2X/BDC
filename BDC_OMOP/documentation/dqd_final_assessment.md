# Final DQD assessment

This report compares three Data Quality Dashboard executions of `bdc_omop`. DQD version 2.9.1 and CDM version 5.4 were used each time. The checks and thresholds were not changed. The adjusted pass rate is the primary figure. It excludes checks that are not applicable and checks that failed because the SQL could not run. The JSON overview percentage only removes threshold failures, so it counts not-applicable checks as passed. Neither percentage is the percentage of clinically correct rows.

## Three executions

| Execution | Start | End | Seconds | Evaluated passes | Threshold failures | Not applicable | SQL errors | JSON overview | Adjusted pass rate |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 2026-11-30 21:35:42 | 2026-11-30 21:38:34 | 172.9 | 812 | 75 | 1,451 | 46 | 2,309/2,384 = 96.85% | 812/887 = 91.54% |
| Technical rerun | 2026-11-30 21:55:59 | 2026-11-30 21:58:37 | 157.1 | 825 | 75 | 1,484 | 0 | 2,309/2,384 = 96.85% | 825/900 = 91.67% |
| Final normalization | 2026-11-30 22:52:40 | 2026-11-30 22:55:20 | 160.2 | 827 | 73 | 1,484 | 0 | 2,311/2,384 = 96.94% | 827/900 = 91.89% |

The dashboard for the final run displays the JSON total as 97% (2,311 pass, 73 fail, 2,384 checks) and the corrected pass percentage as 92% (827/900). The exact adjusted ratio is 91.89%. The dashboard also states that 1,484 of the 2,311 passed checks are not applicable and that none of the 73 failures is a SQL error.

Every execution contains 2,384 checks. The baseline files in `documentation/dqd` and the table `results.dqdashboard_results` were not overwritten. The technical rerun remains in `documentation/dqd/technical_rerun` and `results.dqdashboard_results_technical`. Both preserved results tables still have 2,384 rows. The final run is in `documentation/dqd/final_normalization` and `results.dqdashboard_results_final`, which also has 2,384 rows. `results.dqdashboard_results_baseline` still has 2,384 rows.

The only checks that changed between the technical rerun and the final run are the two unit checks that this normalization was meant to address:

| Check | Technical rerun | Final run |
| --- | --- | --- |
| `concept_plausibleunitconceptids_measurement_measurement_concept_id_3009542` | Fail, 89/89 | Pass, 0/89 |
| `concept_plausibleunitconceptids_measurement_measurement_concept_id_3003338` | Fail, 85/85 | Pass, 0/85 |

No other violation count changed. The monocyte check `3001604` still fails with 6/103. There were no new threshold failures and no SQL errors.

## Technical correction of the cohort tables

The baseline had 46 SQL errors because DQD looks for `COHORT` and `COHORT_DEFINITION` in the results schema. The official DDL creates those tables in the CDM schema instead. Empty `results.cohort` and `results.cohort_definition` were created with the official columns and the two official foreign keys to `omop.concept`. No cohort was invented and no person rows were copied. Both tables still have zero rows.

On the technical rerun, 13 of those 46 checks passed because the tables and columns exist. The other 33 became not applicable because the tables are empty. None became a threshold failure. That is why the adjusted denominator moved from 887 to 900 and the adjusted rate moved from 91.54% to 91.67% before any clinical value changed.

## Unit conversions

L/L and g/L were not clinically wrong units. The conversions put two measurements into the units DQD expects while keeping the original result.

Both rules are in `documentation/mappings/laboratory_unit_conversion.csv`. A row is converted only when the hospital, LOINC code, measurement concept, source unit text, and original unit concept all match. The calculation is `original_value * conversion_factor + conversion_offset`, using the original source number. Other g/L measurements stay in g/L.

| Measurement | Concept | LOINC | Rows | Original unit | Normalized unit | Original range | Normalized range |
| --- | ---: | --- | ---: | --- | --- | --- | --- |
| Hematocrit [Volume Fraction] of Blood by calculation | 3009542 | 20570-8 | 89 | L/L, concept 44777604 | percent, concept 8554 | 0.13 to 0.52, median 0.40 | 13 to 52, median 40 |
| MCHC [Entitic Mass/volume] in Red Blood Cells | 3003338 | 28540-3 | 85 | g/L, concept 8636 | g/dL, concept 8713 | 284 to 358, median 328 | 28.4 to 35.8, median 32.8 |

All 174 rows are from Hospital 2. None of them has a reference range, so `range_low` and `range_high` remain empty. `measurement_concept_id`, the source code, `value_source_value`, `unit_source_value`, and `unit_source_concept_id` are unchanged. The lineage records the original number, the original unit concept, the normalized number, the normalized unit, the rule, the factor, and the offset.

The concepts were checked again in the loaded Athena package. Concept 3009542 is the named hematocrit LOINC concept. Concept 3003338 is the named MCHC LOINC concept. Concept 44777604 is liter per liter. Concept 8636 is gram per liter. Concept 8554 is percent. Concept 8713 is gram per deciliter. All six are current standard concepts. Concept 8753, millimole per liter, was not used.

## sourceValueCompleteness

The check `field_sourcevaluecompleteness_measurement_measurement_source_value` counts distinct source codes, not rows. Its numerator is 151 distinct `measurement_source_value` values that have at least one row with `measurement_concept_id` 0. Its denominator is 281 distinct source values. The percentage is 53.74%, above the 10% threshold. All 12,218 source values are present.

Those 151 codes account for 4,745 unmapped rows. The hospital split is:

| Hospital | Unmapped rows | Distinct codes |
| --- | ---: | ---: |
| Hospital 1 | 869 | 39 |
| Hospital 2 | 0 | 0 |
| Hospital 3 | 3,876 | 142 |

An earlier explanation grouped codes by their text and assigned 2,444 `LAB` rows to Hospital 1 and 2,301 rows to Hospital 3. That was wrong. The same code text occurs in more than one hospital. Of the 2,444 rows whose code starts with `LAB`, 1,575 belong to Hospital 3.

No hospital-and-code pair is partly mapped. Forty-seven code texts are mapped in Hospital 1, 1,440 rows, and unmapped in Hospital 3, 1,224 rows. `LAB2407` has 79 Hospital 1 rows described `Bilirrubina total` with concept 4230543, and 70 Hospital 3 rows with an empty description and concept 0. All 869 unmapped Hospital 1 rows have a description. All 3,876 unmapped Hospital 3 rows have an empty description. This is a source limitation. The mappings were not reopened.

## Remaining threshold failures

The 73 remaining failures are the same root causes as before, without the two unit checks:

| Root cause | Checks | Why it is preserved |
| --- | ---: | --- |
| `gender_concept_id` is 0 | 35 | The source does not define sex. Sex is not inferred from diagnoses. |
| Events more than 60 days after the recorded death, including deprecated during-life duplicates | 20 | The source dates are preserved. The file does not show which date is wrong. |
| Visit category, visit type, and record type left at 0 | 5 | The source does not identify those concepts. |
| Standard or source concepts left unmapped | 4 | The approved mappings do not have a supported target. |
| Empty out-of-scope tables | 6 | Observation period, procedure, observation, condition era, and drug era were outside the ETL. |
| Six monocyte percentages under a count LOINC | 1 | A percentage cannot be turned into a count without a leukocyte count. The LOINC and description identify a count, so the concept was not replaced. |
| Distinct source codes with at least one unmapped row | 1 | The codes are present. Hospital 1 has 869 unmapped rows and Hospital 3 has 3,876. |
| Athena precise ingredients in `DRUG_STRENGTH` | 1 | The class is Precise Ingredient in the approved vocabulary. The vocabulary was not edited. |

The gender group is 32 `plausibleGender` checks, 2 `plausibleGenderUseDescendants` checks, and the `PERSON.gender_concept_id` completeness check. The after-death group is 11 `plausibleBeforeDeath` checks and 9 deprecated `plausibleDuringLife` checks. The unmapped-concept group is `drug_concept_id`, `measurement_concept_id`, `unit_concept_id`, and `measurement_source_concept_id`.

## Limitations for later clinical research

Sex is unknown for all 300 persons. Visit and record-type concepts are unknown. Some clinical dates fall after the recorded death. Hospital 3 laboratory codes have no description and remain unmapped. Some Hospital 1 codes remain unmapped even though a description is present. Six monocyte rows use percent for a count concept. The approved vocabulary contains precise ingredients that fail a zero-tolerance ingredient check. Empty tables reflect the project scope, not missing rows from the source extracts. `results.cohort` and `results.cohort_definition` are empty and are not a study population. `source_release_date` 2026-11-30 is the CDM build date, not a hospital extraction date. The vocabulary version column says `CDM v6.0.0`; the CDM schema version is 5.4.

## Final clinical tables and validation

| Table | Rows |
| --- | ---: |
| PERSON | 300 |
| DEATH | 40 |
| VISIT_OCCURRENCE | 1,825 |
| CONDITION_OCCURRENCE | 10,580 |
| MEASUREMENT | 12,218 |
| DRUG_EXPOSURE | 8,301 |
| Total | 33,264 |

The ETL passed its blocking checks. Exactly 89 hematocrit rows and 85 MCHC rows were converted. The other 12,044 measurement rows match the pre-normalization file. PERSON, DEATH, and VISIT_OCCURRENCE kept their approved file bytes. CONDITION_OCCURRENCE, DRUG_EXPOSURE, and their lineage files kept the hashes from the previous ETL run.

PostgreSQL was not rebuilt and Athena was not reloaded. One transaction updated `value_as_number` and `unit_concept_id` on the 174 measurement rows. The other five clinical tables had the same checksum after the update. `validate_database.py` then found no difference between the database and the exported CSVs.
