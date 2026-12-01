# Reproducibility report

## 1. Objective

Verify that a clean run of the BDC_OMOP ETL and PostgreSQL loader, starting from the original hospital CSV files, the approved Athena vocabulary package, the five mapping dictionaries, and the project code, reproduces the definitive OMOP CSV outputs and loads a complete OMOP CDM v5.4 database without using previous outputs or the existing `bdc_omop` database.

## 2. Software versions

| Component | Version |
|---|---|
| Python | 3.12.0 |
| pandas | 3.1.1 |
| numpy | 2.5.4 |
| psycopg2 | 2.9.10 |
| PostgreSQL | 17.4 |

## 3. Test environment

- Source repository commit at test start: `8b53ddd`
- Isolated working copy: `C:\Users\30678\AppData\Local\Temp\bdc_omop_repro`
- The copy included code, 15 source CSV files, five mapping dictionaries, official DDL, and one Athena ZIP
- Excluded from the copy: previous OMOP output CSV files, `documentation/preservation`, vocabulary caches (`.pkl`), and the previous Athena ZIP folder
- Definitive repository outputs remained outside the copy for comparison
- PostgreSQL test database: `bdc_omop_test` (created for this test only)
- The production database `bdc_omop` was not used for loading and was not modified
- Because `postgres_load.py` hardcodes `DATABASE_NAME = "bdc_omop"`, the isolated copy temporarily used `DATABASE_NAME = "bdc_omop_test"` so the load could target the test database. That local override was not committed

Athena package:

- SHA-256: `c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248`
- Global vocabulary version (`vocabulary_id = 'None'`): `v5.0 29-AUG-26`

## 4. ETL execution

Command run from the isolated copy:

```bash
python scripts/main.py
```

| Item | Result |
|---|---|
| Exit code | 0 |
| Elapsed time | 235.7 seconds |
| Blocking validation failures | 0 |
| Regression validation failures | 0 |
| Passed validation lines reported | 182 |
| Manual exploration scripts required | No |
| Manual CSV or dictionary edits required | No |
| Dependence on previous output CSV files | No |
| Dependence on preservation folder | No |

The ETL wrote the six OMOP tables plus lineage and data-quality files into the isolated `data/output` folder.

## 5. CSV comparison results

Compared against the definitive repository files in `BDC_OMOP/data/output`, ignoring only CRLF versus LF line endings.

| File | Rows | Result |
|---|---:|---|
| PERSON.csv | 300 | Identical |
| DEATH.csv | 40 | Identical |
| VISIT_OCCURRENCE.csv | 1825 | Identical |
| CONDITION_OCCURRENCE.csv | 10580 | Identical |
| MEASUREMENT.csv | 12218 | Identical |
| DRUG_EXPOSURE.csv | 8301 | Identical |
| data_quality_issues.csv | 20626 | Identical |
| diagnosis_lineage.csv | 13884 | Identical |
| measurement_lineage.csv | 12218 | Identical |
| drug_lineage.csv | 8301 | Identical |

Clinical total: **33264**. Column order and full cell content matched for all compared files.

## 6. PostgreSQL loading results

Before the load, PostgreSQL contained `bdc_omop` only. `bdc_omop_test` did not exist.

Command run from the isolated copy after confirming the loader target was `bdc_omop_test`:

```bash
python scripts/postgres_load.py
```

| Item | Result |
|---|---|
| Exit code | 0 |
| Elapsed time | 567.5 seconds |
| Official tables created | Yes |
| Vocabulary tables loaded | 9/9 |
| Clinical tables loaded | 6/6 |
| CDM_SOURCE populated | Yes |
| Primary keys applied | 27 / 0 failed |
| Official indices.sql statements applied | 102 / 0 failed |
| `uq_vocabulary_vocabulary_id` | Added during this load |
| Foreign keys applied | 178 / 0 failed |
| `repair_vocabulary_constraints.py` required | No |

Vocabulary rows loaded: **88021105**. Clinical rows loaded: **33264**.

Note on indexes: the official indices SQL file contains 70 `CREATE INDEX` statements and 32 `CLUSTER` statements. The loader reports 102 applied statements from that file. PostgreSQL catalogs after the load contain 70 non-constraint indexes from those `CREATE INDEX` statements, plus 27 primary-key indexes and 1 unique-constraint index for `uq_vocabulary_vocabulary_id`.

## 7. Database constraints

Checked in PostgreSQL catalogs for `bdc_omop_test`:

| Constraint type | Expected | Found |
|---|---:|---:|
| Primary keys (`contype = 'p'`) | 27 | 27 |
| Foreign keys (`contype = 'f'`) | 178 | 178 |
| Additional UNIQUE on `vocabulary_id` | 1 | 1 |
| Unvalidated foreign keys | 0 | 0 |

## 8. CDM_SOURCE verification

Values stored in `bdc_omop_test.omop.cdm_source`:

| Field | Value |
|---|---|
| cdm_source_name | BDC_OMOP |
| cdm_source_abbreviation | BDC |
| cdm_holder | BDC_OMOP |
| source_release_date | 2026-12-01 |
| cdm_release_date | 2026-12-01 |
| cdm_version | 5.4 |
| cdm_version_concept_id | 902983 |
| vocabulary_version | v5.0 29-AUG-26 |

Confirmed with:

```sql
SELECT vocabulary_version
FROM omop.vocabulary
WHERE vocabulary_id = 'None';
```

Result: `v5.0 29-AUG-26`.

Limitation: `source_release_date` is an administrative placeholder equal to the CDM build date. The hospital files do not provide the real extraction date.

## 9. Database validation

Command run against the isolated loader target:

```bash
python scripts/validate_database.py
```

| Item | Result |
|---|---|
| Exit code | 0 |
| Elapsed time | 2.7 seconds |
| Clinical row total | 33264 |
| CSV-to-database comparison | Passed |
| Result message | Database validation passed |

Known clinical-data limitations (unknown gender concepts, visit concepts set to 0, after-death events, unmapped codes, and similar quality findings) remain present as expected. They are inherited from the source data and approved ETL decisions, not reproducibility failures.

## 10. Conclusion and limitations

The project is reproducible end to end from the original inputs:

- The ETL rebuilds identical OMOP and auxiliary CSV files
- A fresh PostgreSQL database loads the vocabularies and clinical tables correctly
- All 178 foreign keys apply without the historical repair script
- `CDM_SOURCE.vocabulary_version` is the official global package version from `vocabulary_id = 'None'`

Limitations:

- The production loader still hardcodes the database name `bdc_omop`; this test used an isolated copy with a temporary rename to `bdc_omop_test`
- `source_release_date` remains an administrative placeholder
- The existing production database `bdc_omop` still stores the older `vocabulary_version` value `CDM v6.0.0` from the original load; that database was intentionally left unchanged
- DQD was not re-run in this test

## Summary table

| Check | Expected result | Actual result | Status |
|---|---|---|---|
| ETL execution from scratch | Successful | Exit 0 in 235.7 s | PASS |
| Blocking ETL validations | No failures | 0 failures; 182 passed lines | PASS |
| Clinical CSV comparison | 6/6 identical | 6/6 identical | PASS |
| Auxiliary CSV comparison | 4/4 identical | 4/4 identical | PASS |
| Clinical records loaded | 33264 | 33264 | PASS |
| Vocabulary records loaded | 88021105 | 88021105 | PASS |
| Primary keys | 27 | 27 | PASS |
| Official indexes | 102 statements / 70 CREATE INDEX | 102 statements applied; 70 indexes in catalog | PASS |
| Foreign keys | 178 | 178 | PASS |
| Additional UNIQUE constraint | 1 | 1 | PASS |
| Vocabulary version | v5.0 29-AUG-26 | v5.0 29-AUG-26 | PASS |
| Database validation | Successful | Exit 0 | PASS |
