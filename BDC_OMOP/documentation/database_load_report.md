# Database load report

## PostgreSQL environment
- Server version: PostgreSQL 17.4 on x86_64-windows, compiled by msvc-19.42.34436, 64-bit
- Host: 127.0.0.1:5432
- User: postgres
- Database: bdc_omop
- Schemas: omop, results
- Other databases on this server were not opened or modified.
- The password is not recorded here.

## Official DDL
- OHDSI/CommonDataModel v5.4.3
- Commit: 746a15e0fb36a95ba6cc0993737f1273bbad92f2
- Files: OMOPCDM_postgresql_5.4_ddl.sql, primary keys, constraints, and indices.

## Vocabulary package
- SHA-256: c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248
- The hash was calculated from the zip on disk before the strengthened validation and matches the approved value.
- The previous vocabulary package without RxNorm was not used.

## Row counts
- VOCABULARY.csv: source 48, loaded 48, 0.0 seconds
- DOMAIN.csv: source 50, loaded 50, 0.0 seconds
- CONCEPT_CLASS.csv: source 433, loaded 433, 0.0 seconds
- RELATIONSHIP.csv: source 724, loaded 724, 0.0 seconds
- CONCEPT.csv: source 4682541, loaded 4682541, 18.0 seconds
- CONCEPT_RELATIONSHIP.csv: source 38881954, loaded 38881954, 71.2 seconds
- CONCEPT_SYNONYM.csv: source 2517632, loaded 2517632, 4.1 seconds
- CONCEPT_ANCESTOR.csv: source 38971155, loaded 38971155, 28.9 seconds
- DRUG_STRENGTH.csv: source 2966568, loaded 2966568, 7.0 seconds
- PERSON.csv: source 300, loaded 300, 0.1 seconds
- DEATH.csv: source 40, loaded 40, 0.0 seconds
- VISIT_OCCURRENCE.csv: source 1825, loaded 1825, 0.0 seconds
- CONDITION_OCCURRENCE.csv: source 10580, loaded 10580, 0.1 seconds
- MEASUREMENT.csv: source 12218, loaded 12218, 0.2 seconds
- DRUG_EXPOSURE.csv: source 8301, loaded 8301, 0.1 seconds
- Clinical total: 33264
- cdm_source: 1

## Constraints and indexes
- OMOPCDM_postgresql_5.4_primary_keys.sql: 27 applied, 0 not applied
- OMOPCDM_postgresql_5.4_indices.sql: 102 applied, 0 not applied
- OMOPCDM_postgresql_5.4_constraints.sql during the load: 176 applied, 2 not applied
- The two statements that PostgreSQL rejected were `fpk_concept_vocabulary_id` and `fpk_source_to_concept_map_target_vocabulary_id`. Both reference `vocabulary(vocabulary_id)`. The official v5.4.3 primary-key script does not declare a primary key or unique constraint on that column, and the official index is not unique. The official SQL files were not edited and no row was deleted.
- Before adding a local constraint, the loaded table was checked again: 48 rows, 48 distinct `vocabulary_id` values, no null `vocabulary_id`, and no `concept` row pointing at a missing `vocabulary_id`.
- `scripts/repair_vocabulary_constraints.py` then added `uq_vocabulary_vocabulary_id` on `omop.vocabulary(vocabulary_id)` and executed only those two official statements. All three constraints are validated. This unique constraint is a PostgreSQL compatibility correction. It is not part of the official v5.4.3 DDL. 

## Validation
- `scripts/validate_database.py` was run on the existing database. It did not reload tables.
- Row counts match the exported CSVs. The cell-by-cell comparison of the six clinical tables found no difference.
- Primary keys are unique. Clinical rows point at an existing person, and populated visit identifiers point at that person's visit.
- Every official NOT NULL column in the six clinical tables is populated.
- Every non-zero concept identifier in those tables exists in `concept`. Source concepts are not required to be standard or current.
- Non-zero standard targets were checked with `standard_concept IS DISTINCT FROM 'S'`, so a SQL NULL in that flag is a failure. `measurement.unit_concept_id` is included and must be a current standard Unit concept when it is not zero.
- `concept_id` 0 remains the loaded "No matching concept" row. Required concept fields use 0 when the source has no standard concept. Nullable fields stay SQL NULL when the source does not provide them. Unknown person, visit, provider, care site, and event identifiers are not stored as 0.
- Where a datetime is present, its calendar date matches the corresponding date column, including recorded times of 00:00:00. Birth datetime matches year, month, and day.

## CDM_SOURCE
- cdm_source_name: BDC_OMOP
- cdm_source_abbreviation: BDC
- cdm_holder: BDC_OMOP
- source_release_date: 2026-11-30
- cdm_release_date: 2026-11-30
- cdm_version: 5.4
- cdm_version_concept_id: 902983
- vocabulary_version: CDM v6.0.0

## Metadata decisions
- cdm_holder is BDC_OMOP. The source files do not name a data-owning institution.
- source_release_date is an administrative placeholder. OMOP defines it as the source extraction date, and the hospital files do not contain that date. The stored value is the CDM build date, 2026-11-30, the same value as cdm_release_date. It is not the hospital extraction date.
- cdm_version is 5.4. This is the clinical model version.
- cdm_version_concept_id is 902983, verified in the loaded CONCEPT table as OMOP CDM Version 5.4.3.
- vocabulary_version is CDM v6.0.0. This is the vocabulary package label, not the CDM schema version.

## Out-of-scope tables
- OBSERVATION_PERIOD, PROVIDER, CARE_SITE, and LOCATION remain empty. They were not invented.
- CONCEPT_METADATA, CONCEPT_RELATIONSHIP_METADATA, and PACK_CONTENT are present in the Athena package. They are not tables in the official CDM v5.4.3 DDL, so they were not loaded into omop.
- Lineage and data-quality files remain CSV files. They were not added to the official CDM tables.

## Loading limitations
- No official constraint was removed. A statement that PostgreSQL rejected is listed above with its error.
- No source row was deleted to make a constraint pass.
- Text values longer than an official varchar limit stop the load. They are not truncated.
- Some Athena concept names contain a double quote. The vocabulary COPY uses a quote character that does not occur in those files, so the quote stays inside the name and the tab delimiter is preserved.
- The first DQD execution is recorded in documentation/dqd_initial_assessment.md. The six clinical tables were not changed by that run.

## DQD environment
- R 4.6.1 (2026-06-24) is installed at C:/Program Files/R/R-4.6.1/bin/Rscript.exe. It is not on PATH. R 4.3.1 is also installed and was not used.
- User library: C:/Users/30678/AppData/Local/R/win-library/4.6.
- Installed versions: DatabaseConnector 8.0.0, SqlRender 1.20.0, ParallelLogger 3.5.1, DataQualityDashboard 2.9.1. They were built under R 4.6.2 and load under R 4.6.1.
- Java 22 (build 22+36-2370). JDBC driver postgresql-42.7.3.jar, 1089312 bytes, in database/jdbc.
- The results schema was empty before execution. The six clinical tables were not modified for this run.
- scripts/run_dqd.R passes arguments that exist on the installed executeDqChecks: cdmVersion 5.4, schemas omop and results, source name BDC_OMOP, and check levels TABLE, FIELD, and CONCEPT. Default thresholds and the default table exclusions are unchanged.

## DQD execution
- DataQualityDashboard 2.9.1 finished at 2026-11-30 21:38:34. Elapsed time 172.9 seconds. The metadata names the source BDC_OMOP.
- Official overview: 2384 checks, 2309 passed, 75 threshold failures, 46 execution errors. The official pass percentage is 96.85% of all 2384 checks. That passed count includes not-applicable checks and the 46 execution errors, because only a threshold failure reduces it.
- Evaluated without an error: 812 passed and 75 failed. 1451 checks were not applicable. The 46 errors are all missing COHORT and COHORT_DEFINITION tables in the results schema. They are not clinical quality failures.
- The JSON and the results.dqdashboard_results table contain 2384 rows. The first CSV write used a doubled path and did not create a file. The CSV was then written from that same JSON. The baseline JSON was not regenerated.
- scripts/view_dqd.R opens the baseline JSON with viewDqDashboard.
