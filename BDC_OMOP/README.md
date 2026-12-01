# BDC_OMOP

Academic ETL that transforms laboratory data from three hospitals into OMOP CDM v5.4 CSV tables.

## Python version

Use **Python 3.12**.

## Install dependencies

From this folder:

```bash
pip install -r requirements.txt
```

The ETL itself needs `pandas` and `numpy`. `psycopg2` is listed for the later PostgreSQL load and is not required to generate the CSV files.

## Source files

Place the original hospital CSV files in:

```text
data/source/
```

Expected files include the patient, diagnosis, laboratory, medication, and vital-sign extracts for Hospitals 1, 2, and 3.

## Athena vocabulary

Place the approved Athena vocabulary ZIP in:

```text
data/vocabulary/
```

Approved package used in this project:

- File pattern: `vocabulary_download_v5_{...}.zip`
- SHA-256: `c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248`

Do not rename the contents of the ZIP. The ETL reads the package from that folder.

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
