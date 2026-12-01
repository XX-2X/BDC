# Database load report

This report describes the PostgreSQL load of `bdc_omop`. It distinguishes the original load, the later code improvements, and the metadata still pending on the existing database.

## PostgreSQL environment

- Server version: PostgreSQL 17.4 on x86_64-windows
- Host: 127.0.0.1:5432
- User: postgres
- Database: `bdc_omop`
- Schemas: `omop`, `results`
- Other databases on this server were not opened or modified
- The password is not recorded here

## Official DDL

- OHDSI/CommonDataModel v5.4.3
- Commit: `746a15e0fb36a95ba6cc0993737f1273bbad92f2`
- Files: `OMOPCDM_postgresql_5.4_ddl.sql`, primary keys, constraints, and indices
- The official SQL files were not edited

## Vocabulary package

- SHA-256: `c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248`
- Global vocabulary version from `vocabulary_id = 'None'`: `v5.0 29-AUG-26`
- The earlier package without RxNorm was not used

## Original load results

These counts and constraints describe the load that created the current database.

### Clinical tables

| Table | Rows |
|---|---:|
| PERSON | 300 |
| DEATH | 40 |
| VISIT_OCCURRENCE | 1825 |
| CONDITION_OCCURRENCE | 10580 |
| MEASUREMENT | 12218 |
| DRUG_EXPOSURE | 8301 |
| Clinical total | 33264 |
| CDM_SOURCE | 1 |

### Vocabulary tables

| File | Loaded rows |
|---|---:|
| VOCABULARY.csv | 48 |
| DOMAIN.csv | 50 |
| CONCEPT_CLASS.csv | 433 |
| RELATIONSHIP.csv | 724 |
| CONCEPT.csv | 4682541 |
| CONCEPT_RELATIONSHIP.csv | 38881954 |
| CONCEPT_SYNONYM.csv | 2517632 |
| CONCEPT_ANCESTOR.csv | 38971155 |
| DRUG_STRENGTH.csv | 2966568 |

### Constraints and indexes after the original load

- Primary keys: 27 applied
- Official indexes: 102 applied
- Official foreign keys during the first load: 176 applied, 2 not applied
- The two rejected statements were `fpk_concept_vocabulary_id` and `fpk_source_to_concept_map_target_vocabulary_id`
- Cause: the official v5.4.3 primary-key script does not declare uniqueness on `vocabulary.vocabulary_id`
- `scripts/repair_vocabulary_constraints.py` then added `uq_vocabulary_vocabulary_id` and applied those two official foreign keys
- After that repair, the database had 178 foreign keys plus the local UNIQUE constraint

### Validation of the original load

- `scripts/validate_database.py` matched the six clinical tables to the exported CSV files
- Primary keys were unique
- Clinical rows pointed at an existing person, and populated visit identifiers pointed at that person's visit
- Required concept fields used `0` when no standard concept was available; nullable fields stayed SQL NULL when the source did not provide them

### CDM_SOURCE as stored in the current database

These values are still present in the existing `bdc_omop` database. They have not been rewritten by the later code changes.

- cdm_source_name: BDC_OMOP
- cdm_source_abbreviation: BDC
- cdm_holder: BDC_OMOP
- source_release_date: 2026-11-30
- cdm_release_date: 2026-11-30
- cdm_version: 5.4
- cdm_version_concept_id: 902983
- vocabulary_version: `CDM v6.0.0`

Notes:

- `cdm_holder` is the project name because the source files do not name a data-owning institution
- `source_release_date` is an administrative placeholder equal to the CDM build date; it is not the hospital extraction date
- `cdm_version` is the clinical model version 5.4
- The stored `vocabulary_version` was taken from `vocabulary_id = 'CDM'` during the original load

## Code improvements after the original load

These changes are in the repository. They affect future loads. They have not been applied by reloading the existing database.

1. `postgres_load.py` now reads `CDM_SOURCE.vocabulary_version` from:

   ```sql
   SELECT vocabulary_version
   FROM omop.vocabulary
   WHERE vocabulary_id = 'None'
   ```

   For the approved Athena package, that value is `v5.0 29-AUG-26`.

2. `postgres_load.py` now creates `uq_vocabulary_vocabulary_id` before applying the official foreign keys, so a new installation can apply all 178 foreign keys without a separate repair step.

3. If a required primary key, index, or foreign key cannot be applied, the loader exits with a non-zero status and does not treat the load as fully successful.

4. `repair_vocabulary_constraints.py` is kept only as historical evidence. It is not required for a new installation.

## Pending change on the existing database

The current `bdc_omop.cdm_source.vocabulary_version` still contains `CDM v6.0.0`.

A future reload with the updated loader would store `v5.0 29-AUG-26` instead. That update has not been applied yet, because this review does not reload or rewrite the existing database.

The UNIQUE vocabulary constraint and the two previously missing foreign keys are already present in the current database from the earlier repair.

## Out-of-scope tables

- `OBSERVATION_PERIOD`, `PROVIDER`, `CARE_SITE`, and `LOCATION` remain empty
- Athena files `CONCEPT_METADATA.csv`, `CONCEPT_RELATIONSHIP_METADATA.csv`, and `PACK_CONTENT.csv` were not loaded because they are not part of the official CDM v5.4.3 DDL
- Lineage and data-quality files remain CSV outputs

## Loading limitations

- No official constraint was removed to make the load pass
- No source row was deleted to make a constraint pass
- Text values longer than an official varchar limit stop the load; they are not truncated
- Some Athena concept names contain a double quote, so vocabulary COPY uses a quote character that does not appear in those files

## Related quality work

DQD setup and the three preserved quality runs are documented under `documentation/dqd/` and the DQD assessment files. Those results are separate from this database-load report.
