# DQD follow-up assessment

The baseline execution remains the first Data Quality Dashboard run. This follow-up adds the missing results-schema cohort tables, repeats the dashboard without changing clinical data, and investigates the findings selected in the review. No laboratory conversion and no clinical correction has been applied.

## Baseline preservation

The original results stay in `documentation/dqd`. Copies of the JSON, CSV, failed-check extract, logs, and screenshots are in `documentation/dqd/baseline`. SHA-256 hashes are in `documentation/dqd/baseline/SHA256.txt`.

| File | SHA-256 |
| --- | --- |
| dqd_results.json | `02c085be3a6acaebcdb878457eb7d66e2aff94ed015130e44f7f71bd37cc8a58` |
| dqd_results.csv | `09342f18ab71fdf15cfd2e9f451359fb7e72699ecf2761ef7ea878b3d5327312` |
| dqd_failed_and_errors.csv | `0dde99e48d0679c25e33bdb8e84e277687048e0abff0322924230d459ae99add` |
| dqd_execution.log | `4ee597b82a5033cfbb655b159655e066593ce7e2c161656da4350fbd31cea322` |
| log_DqDashboard_BDC_OMOP.txt | `6500b9171baaaadf07656fbde13cf96cd74d77d64fe1da5a7b81c9735679bd0f` |
| dashboard_categories.png | `bb834e4ce6e87556f44570cf84bc6c31d481a22a4a18500f8e970edcc0c7d728` |
| dashboard_overview.png | `f018ea796744e9a1f9284dedf96b6b58961867322c62325fb8a632ab1889cefd` |
| dashboard_summary.png | `59afa0179f782604f3f08051a33a6f3dfdf1fd983f2cfb143795a05d28a604bb` |

`results.dqdashboard_results` still has 2,384 rows. `results.dqdashboard_results_baseline` is a copy of that table and also has 2,384 rows. `scripts/run_dqd.R` now requires a separate output folder and results table. It refuses to write into `documentation/dqd` or into `results.dqdashboard_results`, and it refuses to replace an existing JSON.

Three baseline percentages remain distinct:

| Metric | Calculation | Result |
| --- | --- | --- |
| JSON overview | 2,309 / 2,384 | 96.85% |
| Dashboard, counting SQL errors as failures | 2,263 / 2,384 | 94.92% |
| Adjusted, excluding not applicable and SQL errors | 812 / 887 | 91.54% |

The adjusted rate is the project indicator. It counts checks that could be evaluated. It is not the percentage of clinically correct records. The JSON rate stays at 96.85% because only the 75 threshold failures reduce its numerator. That numerator includes not-applicable checks and, in the baseline, the 46 SQL errors.

## Technical rerun

DQD 2.9.1 reads `COHORT` and `COHORT_DEFINITION` from the results schema. The installed table specification labels their schema `COHORT`, and `executeDqChecks` binds that label to `resultsDatabaseSchema`. The official OMOP CDM v5.4.3 DDL creates the same two tables in the CDM schema. Both already exist, empty, as `omop.cohort` and `omop.cohort_definition`. The official DDL files were not edited.

`scripts/create_dqd_cohort_tables.py` created empty `results.cohort` and `results.cohort_definition` with the official columns. It also added the two official foreign keys from `cohort_definition` to `omop.concept`. Both tables still contain 0 rows. No cohort was invented and no person was copied.

The second execution used the same thresholds, check levels, CDM version, and vocabulary exclusions as the baseline.

- Output: `documentation/dqd/technical_rerun`
- Results table: `results.dqdashboard_results_technical` (2,384 rows)
- Started: 2026-11-30 21:55:59
- Finished: 2026-11-30 21:58:37
- Duration: 157.1 seconds
- DQD version: 2.9.1
- CDM source: BDC_OMOP

| Status | Baseline | Technical rerun |
| --- | ---: | ---: |
| Total checks | 2,384 | 2,384 |
| Evaluated passes | 812 | 825 |
| Threshold failures | 75 | 75 |
| Not applicable | 1,451 | 1,484 |
| SQL errors | 46 | 0 |
| JSON overview | 2,309 / 2,384 = 96.85% | 2,309 / 2,384 = 96.85% |
| Adjusted pass rate | 812 / 887 = 91.54% | 825 / 900 = 91.67% |

The 46 baseline errors were the only checks whose status changed. Thirteen became passes: the table-existence checks and the field-existence checks for the columns that are present. Thirty-three became not applicable because the tables are empty, including required-value, datatype, foreign-key, completeness, and plausible-date checks. None became a threshold failure. The 75 threshold failures have the same violation counts as the baseline. The six clinical tables did not change. Checksums taken before and after the rerun match, and the row counts remain 300, 40, 1,825, 10,580, 12,218, and 8,301.

The row-level change list is `documentation/dqd/technical_rerun/check_status_changes.csv`.

## Hematocrit proposal

Concept 3009542 is `Hematocrit [Volume Fraction] of Blood by calculation`, LOINC `20570-8`. DQD accepts only unit concept 8554, `percent`.

All 89 rows come from Hospital 2. The source code is `20570-8`, the source description is `Hematocrit [Volume Fraction] of Blood`, and the source unit is `L/L`. The loaded unit is concept 44777604, `liter per liter`. The source reference range is empty, and `range_low` and `range_high` are null.

| Statistic | value_as_number | After multiplying by 100 |
| --- | ---: | ---: |
| Minimum | 0.13 | 13 |
| Median | 0.40 | 40 |
| Maximum | 0.52 | 52 |

A hematocrit of 0.40 L/L is 40%. The distribution is compatible with a percentage. The proposed conversion, not applied, is:

`value_as_number_new = value_as_number * 100`

`unit_concept_id_new = 8554`

`value_source_value`, `unit_source_value`, and the lineage stay on the original text. There is no source range to transform. Changing only the unit concept and leaving 0.40 in `value_as_number` would be wrong, because 0.40 percent is not the recorded hematocrit.

If this conversion is later approved, the hematocrit unit check should pass. It is one of the 75 threshold failures.

## MCHC proposal

Concept 3003338 is `MCHC [Entitic Mass/volume] in Red Blood Cells`, LOINC `28540-3`. DQD accepts unit 8713, `gram per deciliter`, or unit 8753, `millimole per liter`.

All 85 rows come from Hospital 2. The source unit is `g/L`, loaded as concept 8636, `gram per liter`. The source reference range is empty.

| Statistic | value_as_number | After dividing by 10 |
| --- | ---: | ---: |
| Minimum | 284 | 28.4 |
| Median | 328 | 32.8 |
| Maximum | 358 | 35.8 |

Dividing by 10 converts g/L to g/dL. A median of 32.8 g/dL is a plausible MCHC. The proposed conversion, not applied, is:

`value_as_number_new = value_as_number / 10`

`unit_concept_id_new = 8713`

The original value and unit remain in the source fields and in the lineage. A conversion to mmol/L is not proposed: it needs a molar mass that the source does not provide. Concept 8713 was confirmed in the loaded vocabulary as `gram per deciliter`, UCUM `g/dL`.

If this conversion is later approved, the MCHC unit check should pass. It is a second threshold failure.

## Monocyte investigation

Concept 3001604 is `Monocytes [#/volume] in Blood`, LOINC `26484-6`. DQD accepts three units:

| concept_id | Name | UCUM |
| ---: | --- | --- |
| 8848 | thousand per microliter | `10*3/uL` |
| 8961 | thousand per cubic millimeter | `10*3/mm3` |
| 9444 | billion per liter | `10*9/L` |

The lineage has 105 Hospital 2 rows with this code and the description `Monocytes [#/volume] in Blood`. The check denominator is 103 because its SQL ignores rows whose `unit_concept_id` is 0.

| Source unit | Rows | unit_concept_id | Values | In this check |
| --- | ---: | ---: | --- | --- |
| `10^9/L` | 97 | 9444 | 0 to 1.2, median 0.3 | Accepted |
| `%` | 6 | 8554 | 0, 8, 10, 11, 12, 16 | Violations |
| `109/L` | 2 | 0 | 0.1 and 0.3 | Excluded, because the unit concept is 0 |

The six violations are measurement ids 4468, 5061, 5783, 6282, 6325, and 6565. The unit text `%` is correctly represented by concept 8554, but percent is a fraction of leukocytes, not a count per volume. The LOINC code and the source description identify a count. Converting those six percentages to `10^9/L` would require a leukocyte count that these rows do not contain. Replacing the measurement concept with a percentage concept would contradict the recorded LOINC code and description.

No correction is proposed. The finding is inconsistent source information: one LOINC code is accompanied by both a count unit and a percentage. The two `109/L` rows remain unmapped under the approved unit rules and are outside this check.

## sourceValueCompleteness

The exact check is `field_sourcevaluecompleteness_measurement_measurement_source_value`. Its description is the number of source values with a zero standard concept divided by the number of distinct source values. The executed SQL is in `documentation/dqd/investigation_sql/source_value_completeness.sql`.

The numerator is the number of distinct `measurement_source_value` values that occur on at least one row with `measurement_concept_id = 0`. The denominator is the number of distinct source values, plus one when any source value is null. It is not a row count.

| Quantity | Result |
| --- | ---: |
| Measurement rows | 12,218 |
| Null source values | 0 |
| Blank source values | 0 |
| Distinct source values, the DQD denominator | 281 |
| Distinct source values with a zero concept, the DQD numerator | 151 |
| Percentage | 53.74% |
| Threshold | 10% |

The 151 distinct source values explain all 4,745 unmapped measurement rows. Grouping those values by hospital and code, rather than by the code text alone, gives the approved clinical counts:

| Hospital | Unmapped rows | Distinct codes |
| --- | ---: | ---: |
| Hospital 1 | 869 | 39 |
| Hospital 2 | 0 | 0 |
| Hospital 3 | 3,876 | 142 |
| Total | 4,745 | 181 code occurrences, 151 distinct texts |

An earlier draft of this section said 108 `LAB` codes and 2,444 Hospital 1 rows, plus 43 Hospital 3 codes and 2,301 rows. That split followed the letters in the code and ignored the hospital. `LAB` codes occur in both Hospital 1 and Hospital 3, so 1,575 of those 2,444 rows belong to Hospital 3. The remaining 2,301 rows are Hospital 3 codes that do not start with `LAB`.

No hospital-and-code pair is partly mapped. A code is mapped for every row of one hospital or for none of them. Forty-seven code texts occur in both Hospital 1 and Hospital 3. Hospital 1 maps all 1,440 of those rows. Hospital 3 leaves all 1,224 unmapped because it has no analyte description and no approved crosswalk. `LAB2407` is an example: 79 Hospital 1 rows described `Bilirrubina total` use concept 4230543, and 70 Hospital 3 rows with an empty description stay at concept 0. All 869 unmapped Hospital 1 rows have a description. All 3,876 unmapped Hospital 3 rows have an empty description. The blank description does not remove a mapping inside Hospital 1.

This is a check-specific result combined with a source limitation. It is not evidence that the ETL lost laboratory codes. The check is not a reason to reopen the approved mappings.

## DRUG_STRENGTH

The exact check is `field_fkclass_drug_strength_ingredient_concept_id`. The SQL requires `concept_class_id = 'Ingredient'` and is saved in `documentation/dqd/investigation_sql/drug_strength_fk_class.sql`.

| Quantity | Result |
| --- | ---: |
| Violations | 3,587 |
| Denominator | 2,966,568 |
| Percentage | 0.12% |
| Threshold | 0% |
| Distinct concepts | 28 |
| Class found | Precise Ingredient |

All 28 concepts are RxNorm precise ingredients, and their `standard_concept` is null. Examples include `sodium acetate trihydrate` (19092167, 1,555 rows) and `glycopyrrolate` (963353, 563 rows). The same 28 concepts have class `Precise Ingredient` in `CONCEPT.csv` inside the approved Athena package. The PostgreSQL load copied that file and did not change the class. This is a difference between the distributed vocabulary and the class DQD expects. The vocabulary rows should not be edited to satisfy the check.

## Root-cause classification of the 75 failures

The 75 failures are 75 checks, not 75 independent clinical problems. No failure changed between the baseline and the technical rerun.

| Root cause | Checks | Action |
| --- | ---: | --- |
| `gender_concept_id` is 0, so sex-specific concepts cannot be confirmed | 35 | Preserve. Do not infer sex from diagnoses. |
| Events more than 60 days after the recorded death, including the deprecated during-life duplicates | 20 | Preserve the source dates and document the limitation. |
| Visit category, visit type, and record type intentionally left at 0 | 5 | Preserve. |
| Standard or source concepts left unmapped because the source does not identify them | 4 | Preserve the approved mappings. |
| Empty out-of-scope tables: observation period, procedure, observation, condition era, and drug era | 6 | Document the scope. Do not fill the tables. |
| Hematocrit stored as L/L and MCHC stored as g/L | 2 | Proposed in this investigation. Approved and applied afterward. See `dqd_final_assessment.md`. |
| Six monocyte rows recorded as a percentage under a count LOINC | 1 | No correction. The source is inconsistent. |
| Distinct laboratory codes with at least one unmapped row | 1 | No lost codes. Hospital 1 has 869 unmapped rows across 39 codes. Hospital 3 has 3,876 unmapped rows across 142 codes. |
| Athena precise ingredients in `DRUG_STRENGTH` | 1 | Vocabulary limitation. Do not edit Athena. |

The gender group is 32 `plausibleGender` checks, 2 `plausibleGenderUseDescendants` checks, and the `PERSON.gender_concept_id` completeness check. The after-death group is 11 `plausibleBeforeDeath` checks and 9 deprecated `plausibleDuringLife` checks on the same dates. The unmapped-concept group is `drug_concept_id`, `measurement_concept_id`, `unit_concept_id`, and `measurement_source_concept_id`.

## Proposed corrections and expected impact

No correction had been implemented when this investigation was written. The only changes ready for review were the two unit rescalings:

- 89 hematocrit rows: multiply the number by 100 and use percent, concept 8554.
- 85 MCHC rows: divide the number by 10 and use gram per deciliter, concept 8713.

Those two changes would address two of the 75 threshold failures if the values and units move together. They would not change the gender, visit, death-date, unmapped-code, monocyte, or vocabulary findings. The technical rerun has already removed the 46 SQL errors from the execution. The adjusted rate after that technical change is 91.67% (825/900).

The conversions were approved after this investigation and applied from the original source values. The measured DQD result is in `documentation/dqd_final_assessment.md`.

## Remaining limitations

- Sex is unknown for every person. Hospital 1 supplies codes 1 and 2 without a dictionary, and the other hospitals do not supply sex.
- Visit category, visit type, and the clinical record-type concepts remain 0.
- Dates after the recorded death are preserved because the source does not show which date is wrong.
- Hospital 3 laboratory codes remain unmapped: 3,876 rows and 142 codes, all with an empty description. Hospital 1 still has 869 unmapped rows across 39 codes, and those rows do have descriptions. The descriptions were not sufficient for an approved concept.
- Six monocyte percentages conflict with a count LOINC. Two monocyte rows use the unmapped unit text `109/L`.
- `DRUG_STRENGTH` contains Athena precise ingredients that fail a zero-tolerance ingredient-class check.
- `OBSERVATION_PERIOD`, `PROCEDURE_OCCURRENCE`, `OBSERVATION`, `CONDITION_ERA`, and `DRUG_ERA` are empty by scope.
- The results cohort tables exist and are empty. They do not represent a study cohort.
