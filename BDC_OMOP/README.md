# BDC_OMOP

Academic ETL that transforms clinical data from three hospitals into OMOP CDM v5.4 CSV tables.

## Python version

Use **Python 3.12**.

## Install dependencies

From this folder:

```bash
pip install -r requirements.txt
```

The ETL itself needs `pandas` and `numpy`. `psycopg2` is required for the PostgreSQL load.

## Source files

Place the original hospital CSV files in:

```text
data/source/
```

Expected files include the patient, diagnosis, laboratory, medication, and vital-sign extracts for Hospitals 1, 2, and 3.

## Mapping dictionaries

Keep the five approved dictionaries in:

```text
documentation/mappings/
```

Required files:

- `laboratory_test_mapping.csv`
- `laboratory_unit_mapping.csv`
- `laboratory_unit_conversion.csv`
- `drug_product_mapping.csv`
- `drug_route_mapping.csv`

## Athena vocabulary

Place exactly one approved Athena vocabulary ZIP in:

```text
data/vocabulary/
```

The loader and the ETL both expect a single ZIP in that folder.

Approved package used in this project:

- File pattern: `vocabulary_download_v5_*.zip`
- SHA-256: `c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248`
- Global vocabulary version (`vocabulary_id = 'None'`): `v5.0 29-AUG-26`

Do not rename the contents of the ZIP.

## Run the ETL

From this folder (`BDC_OMOP`):

```bash
python scripts/main.py
```

The script builds the tables, runs the validations, and only then replaces the output CSV files.

## OMOP tables produced

| Table | Expected rows |
|---|---:|
| PERSON | 300 |
| DEATH | 40 |
| VISIT_OCCURRENCE | 1825 |
| CONDITION_OCCURRENCE | 10580 |
| MEASUREMENT | 12218 |
| DRUG_EXPOSURE | 8301 |

The ETL also writes lineage and data-quality files next to these tables.

## Output location

Results are written to:

```text
data/output/
```

Main files:

- `PERSON.csv`
- `DEATH.csv`
- `VISIT_OCCURRENCE.csv`
- `CONDITION_OCCURRENCE.csv`
- `MEASUREMENT.csv`
- `DRUG_EXPOSURE.csv`
- `diagnosis_lineage.csv`
- `measurement_lineage.csv`
- `drug_lineage.csv`
- `data_quality_issues.csv`

## If a validation fails

A structural validation failure stops the ETL before the definitive CSV files are replaced. Existing outputs stay unchanged. The console report shows which check failed.

## Load the OMOP database

PostgreSQL used in this project: **17.4**.

### Prepare an empty database

`postgres_load.py` creates the database `bdc_omop` if it does not exist. It creates the schemas `omop` and `results`. If `bdc_omop` already contains tables, the script stops and does not overwrite them.

### Connection and credentials

Set these environment variables before running the load scripts:

```text
PGHOST=127.0.0.1
PGPORT=5432
PGUSER=postgres
PGPASSWORD=<your password>
```

The password is read from the environment only. It is never stored in the repository.

### Load the database

From this folder:

```bash
python scripts/postgres_load.py
```

The script:

1. Creates the official OMOP CDM v5.4 tables.
2. Loads the Athena vocabulary tables.
3. Loads the six clinical CSV tables from `data/output/`.
4. Populates `CDM_SOURCE`.
5. Applies official primary keys and indexes.
6. Adds the local uniqueness constraint on `vocabulary.vocabulary_id`.
7. Applies the official foreign keys.
8. Validates the loaded clinical data against the CSV files.

For a new installation, do **not** run `repair_vocabulary_constraints.py`. That script is historical evidence only.

### Validate an existing database

```bash
python scripts/validate_database.py
```

This checks the current `bdc_omop` contents against the exported CSV files. It does not reload data.

### Tables loaded

Vocabulary tables from Athena, plus:

- PERSON
- DEATH
- VISIT_OCCURRENCE
- CONDITION_OCCURRENCE
- MEASUREMENT
- DRUG_EXPOSURE
- CDM_SOURCE

Expected clinical total: **33264** rows.

### If a validation or constraint fails

The loader reports the failure and exits with a non-zero status. A failed primary key, index, or foreign key is treated as a failed load. Existing project databases are not overwritten by a later run.
