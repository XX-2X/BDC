"""Create the project database and load the official OMOP CDM v5.4 tables.

The connection comes from PGHOST, PGPORT, PGUSER, and PGPASSWORD.
The password is never written to a file, the report, or the console.

The database name is bdc_omop. Schemas are omop and results.
An existing database is not overwritten.
"""

from __future__ import annotations

# Standard library
import csv
import hashlib
import os
import sys
import time
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

# Database driver
import psycopg2
from psycopg2 import sql

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DDL_DIR = PROJECT_ROOT / "database" / "ddl"
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"
REPORT_PATH = PROJECT_ROOT / "documentation" / "database_load_report.md"

# Official CDM metadata
CDM_TAG = "v5.4.3"
CDM_COMMIT = "746a15e0fb36a95ba6cc0993737f1273bbad92f2"
CDM_VERSION = "5.4"
CDM_VERSION_CONCEPT_ID = 902983
VOCABULARY_SHA256 = "c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248"
EVALUATION_DATE = date(2026, 11, 29)
DATABASE_NAME = "bdc_omop"
SCHEMA = "omop"
UNIQUE_VOCABULARY_CONSTRAINT = "uq_vocabulary_vocabulary_id"
EXPECTED_PRIMARY_KEYS = 27
EXPECTED_INDEXES = 102
EXPECTED_FOREIGN_KEYS = 178

VOCABULARY_FILES = (
    "VOCABULARY.csv",
    "DOMAIN.csv",
    "CONCEPT_CLASS.csv",
    "RELATIONSHIP.csv",
    "CONCEPT.csv",
    "CONCEPT_RELATIONSHIP.csv",
    "CONCEPT_SYNONYM.csv",
    "CONCEPT_ANCESTOR.csv",
    "DRUG_STRENGTH.csv",
)
EXTRA_VOCABULARY_FILES = (
    "CONCEPT_METADATA.csv",
    "CONCEPT_RELATIONSHIP_METADATA.csv",
    "PACK_CONTENT.csv",
)
CLINICAL_FILES = (
    "PERSON.csv",
    "DEATH.csv",
    "VISIT_OCCURRENCE.csv",
    "CONDITION_OCCURRENCE.csv",
    "MEASUREMENT.csv",
    "DRUG_EXPOSURE.csv",
)
EXPECTED_ROWS = {
    "person": 300,
    "death": 40,
    "visit_occurrence": 1825,
    "condition_occurrence": 10580,
    "measurement": 12218,
    "drug_exposure": 8301,
}
VARCHAR_LIMITS = {
    "person": {"person_source_value": 50, "gender_source_value": 50, "race_source_value": 50, "ethnicity_source_value": 50},
    "visit_occurrence": {"visit_source_value": 50, "admitted_from_source_value": 50, "discharged_to_source_value": 50},
    "condition_occurrence": {"stop_reason": 20, "condition_source_value": 50, "condition_status_source_value": 50},
    "drug_exposure": {"stop_reason": 20, "lot_number": 50, "drug_source_value": 50, "route_source_value": 50, "dose_unit_source_value": 50},
    "measurement": {"measurement_time": 10, "measurement_source_value": 50, "unit_source_value": 50, "value_source_value": 50},
    "death": {"cause_source_value": 50},
}
BANNED_TOKENS = {"NULL", "None", "nan", "NaN", "<NA>", "NaT"}


def connection_settings() -> dict:
    # Database connection settings from the environment
    password = os.environ.get("PGPASSWORD", "")
    if not password:
        raise SystemExit(
            "PGPASSWORD is not set. The database was not created and no password was invented."
        )
    return {
        "host": os.environ.get("PGHOST") or "127.0.0.1",
        "port": int(os.environ.get("PGPORT") or "5432"),
        "user": os.environ.get("PGUSER") or "postgres",
        "password": password,
    }


def connect(settings: dict, dbname: str):
    connection = psycopg2.connect(dbname=dbname, **settings)
    connection.set_client_encoding("UTF8")
    return connection


class _CountingStream:
    """Count newlines while PostgreSQL reads a COPY stream."""

    def __init__(self, raw) -> None:
        self.raw = raw
        self.newlines = 0

    def read(self, size=-1):
        chunk = self.raw.read(size)
        self.newlines += chunk.count(b"\n")
        return chunk

    def readline(self, size=-1):
        chunk = self.raw.readline(size)
        self.newlines += chunk.count(b"\n")
        return chunk


def vocabulary_zip() -> Path:
    matches = list((PROJECT_ROOT / "data" / "vocabulary").glob("vocabulary_download_v5_*.zip"))
    approved = [path for path in matches if "previous" not in path.parts]
    if len(approved) != 1:
        raise RuntimeError(f"Expected one vocabulary zip, found {len(approved)}.")
    return approved[0]


def vocabulary_sha256(path: Path) -> str:
    """Hash the package that will be loaded and refuse a different file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    found = digest.hexdigest()
    if found != VOCABULARY_SHA256:
        raise RuntimeError(
            f"Vocabulary SHA-256 is {found}. The approved hash is {VOCABULARY_SHA256}. Nothing was loaded."
        )
    return found


def sql_statements(filename: str) -> list[str]:
    text = (DDL_DIR / filename).read_text(encoding="utf-8").replace("@cdmDatabaseSchema", SCHEMA)
    statements = []
    for part in text.split(";"):
        lines = [line for line in part.splitlines() if line.strip() and not line.strip().startswith("--")]
        statement = "\n".join(lines).strip()
        if statement:
            statements.append(statement)
    return statements


def apply_statements(connection, filename: str) -> tuple[list[str], list[str]]:
    """Apply every official SQL statement. Failures are collected and reported."""
    applied = []
    failed = []
    for statement in sql_statements(filename):
        try:
            with connection.cursor() as cursor:
                cursor.execute(statement)
            connection.commit()
            applied.append(statement.splitlines()[0][:160])
        except Exception as exc:
            connection.rollback()
            failed.append(f"{statement.splitlines()[0][:160]} :: {exc}".replace("\n", " "))
    return applied, failed


def ensure_vocabulary_unique(connection) -> str:
    """Add UNIQUE(vocabulary_id) before the official vocabulary foreign keys.

    The official v5.4.3 primary-key script does not declare this uniqueness.
    Without it, PostgreSQL rejects two official foreign keys.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT count(*),
                   count(DISTINCT vocabulary_id),
                   count(*) FILTER (WHERE vocabulary_id IS NULL)
            FROM omop.vocabulary
            """
        )
        rows, distinct, nulls = cursor.fetchone()
        cursor.execute(
            """
            SELECT count(*)
            FROM omop.concept
            LEFT JOIN omop.vocabulary ON vocabulary.vocabulary_id = concept.vocabulary_id
            WHERE vocabulary.vocabulary_id IS NULL
            """
        )
        missing = cursor.fetchone()[0]
    if rows != distinct or nulls or missing:
        raise RuntimeError(
            "vocabulary_id is not a safe unique key. "
            f"rows={rows}, distinct={distinct}, nulls={nulls}, "
            f"concept rows with missing vocabulary_id={missing}. "
            "No constraint was added."
        )
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_constraint WHERE conname = %s", (UNIQUE_VOCABULARY_CONSTRAINT,))
        exists = cursor.fetchone() is not None
    if exists:
        return "already exists"
    with connection.cursor() as cursor:
        cursor.execute(
            """
            ALTER TABLE omop.vocabulary
            ADD CONSTRAINT uq_vocabulary_vocabulary_id UNIQUE (vocabulary_id)
            """
        )
    connection.commit()
    return "added"


def table_columns(connection, table: str) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
            """,
            (SCHEMA, table),
        )
        return [row[0] for row in cursor.fetchall()]


def reject_banned_tokens(path: Path) -> None:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        next(reader)
        for line_number, row in enumerate(reader, start=2):
            for value in row:
                if value in BANNED_TOKENS:
                    raise RuntimeError(f"{path.name} row {line_number} contains the token {value}.")


def reject_long_values(path: Path, table: str) -> None:
    limits = VARCHAR_LIMITS.get(table, {})
    if not limits:
        return
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for line_number, row in enumerate(reader, start=2):
            for column, limit in limits.items():
                value = row.get(column) or ""
                if len(value) > limit:
                    raise RuntimeError(
                        f"{path.name} row {line_number} column {column} has {len(value)} characters. "
                        f"The official limit is {limit}. The value was not truncated."
                    )


def copy_csv(connection, table: str, path: Path) -> tuple[int, int]:
    columns = table_columns(connection, table)
    with path.open(encoding="utf-8", newline="") as handle:
        header = next(csv.reader(handle))
    if [name.lower() for name in header] != columns:
        raise RuntimeError(f"{path.name} columns do not match {SCHEMA}.{table}.")
    reject_banned_tokens(path)
    reject_long_values(path, table)
    copy_sql = sql.SQL(
        "COPY {}.{} FROM STDIN WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')"
    ).format(sql.Identifier(SCHEMA), sql.Identifier(table))
    with path.open("r", encoding="utf-8", newline="") as handle, connection.cursor() as cursor:
        cursor.copy_expert(copy_sql.as_string(connection), handle)
    connection.commit()
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(SCHEMA), sql.Identifier(table)))
        return int(cursor.fetchone()[0]), sum(1 for _ in path.open(encoding="utf-8")) - 1


def copy_vocabulary(connection, archive: zipfile.ZipFile, filename: str) -> tuple[int, int]:
    table = filename[:-4].lower()
    columns = table_columns(connection, table)
    with archive.open(filename) as handle:
        header = handle.readline().decode("utf-8").rstrip("\r\n").split("\t")
    if header != columns:
        raise RuntimeError(f"{filename} columns {header} do not match {SCHEMA}.{table} {columns}.")
    copy_sql = sql.SQL(
        "COPY {}.{} FROM STDIN WITH (FORMAT csv, DELIMITER E'\\t', QUOTE E'\\x01', HEADER true, NULL '', ENCODING 'UTF8')"
    ).format(sql.Identifier(SCHEMA), sql.Identifier(table))
    stream = _CountingStream(archive.open(filename))
    with connection.cursor() as cursor:
        cursor.copy_expert(copy_sql.as_string(connection), stream)
    connection.commit()
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(SCHEMA), sql.Identifier(table)))
        loaded = int(cursor.fetchone()[0])
    return loaded, max(stream.newlines - 1, 0)


def insert_cdm_source(connection) -> None:
    # Populate CDM_SOURCE from the loaded vocabulary metadata
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT concept_name, standard_concept, invalid_reason, valid_start_date, valid_end_date
            FROM omop.concept
            WHERE concept_id = %s
            """,
            (CDM_VERSION_CONCEPT_ID,),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"CDM version concept {CDM_VERSION_CONCEPT_ID} is not in CONCEPT.")
        name, standard, invalid, start, end = row
        if name != "OMOP CDM Version 5.4.3" or standard != "S" or invalid is not None or not (start <= EVALUATION_DATE <= end):
            raise RuntimeError(f"CDM version concept {CDM_VERSION_CONCEPT_ID} is not the current standard concept: {row}.")
        # Official CDM guidance: global vocabulary version comes from vocabulary_id = 'None'
        cursor.execute(
            "SELECT vocabulary_version FROM omop.vocabulary WHERE vocabulary_id = 'None'"
        )
        found = cursor.fetchone()
        if found is None or found[0] is None or str(found[0]).strip() == "":
            raise RuntimeError("vocabulary_id 'None' has no vocabulary_version in VOCABULARY.")
        vocabulary_version = str(found[0]).strip()
        if len(vocabulary_version) > 20:
            raise RuntimeError(
                f"vocabulary_version {vocabulary_version!r} does not fit the official varchar(20). "
                "It was not truncated."
            )
        built = date.today()
        description = (
            "Clinical records from three hospitals transformed to OMOP CDM 5.4. "
            "The source files do not name a data-owning institution and do not contain an extraction date. "
            "cdm_holder is the project name. source_release_date is the date this CDM was built, "
            "the same date as cdm_release_date, because the official column is required. "
            f"The global vocabulary package version is {vocabulary_version} "
            "(from vocabulary.vocabulary_id = 'None'). "
            "OBSERVATION_PERIOD, PROVIDER, CARE_SITE, and LOCATION were not created from the source."
        )
        cursor.execute(
            """
            INSERT INTO omop.cdm_source (
                cdm_source_name, cdm_source_abbreviation, cdm_holder, source_description,
                source_documentation_reference, cdm_etl_reference, source_release_date,
                cdm_release_date, cdm_version, cdm_version_concept_id, vocabulary_version
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                "BDC_OMOP",
                "BDC",
                "BDC_OMOP",
                description,
                "documentation/technical_report.md",
                "scripts/main.py",
                built,
                built,
                CDM_VERSION,
                CDM_VERSION_CONCEPT_ID,
                vocabulary_version,
            ),
        )
    connection.commit()


def scalar(connection, query: str, params=None):
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        return cursor.fetchone()[0]


def validate(connection) -> list[str]:
    """Independent checks against the loaded tables. Failures are returned, not repaired."""
    problems = []
    for table, expected in EXPECTED_ROWS.items():
        found = scalar(connection, f"SELECT count(*) FROM omop.{table}")
        if found != expected:
            problems.append(f"{table} has {found} rows; the CSV has {expected}.")
    for table, column in (
        ("person", "person_id"),
        ("visit_occurrence", "visit_occurrence_id"),
        ("condition_occurrence", "condition_occurrence_id"),
        ("measurement", "measurement_id"),
        ("drug_exposure", "drug_exposure_id"),
    ):
        duplicate = scalar(
            connection,
            f"SELECT count(*) - count(DISTINCT {column}) FROM omop.{table}",
        )
        if duplicate:
            problems.append(f"{table}.{column} has {duplicate} duplicate values.")
    if scalar(connection, "SELECT count(*) FROM omop.death") != scalar(connection, "SELECT count(DISTINCT person_id) FROM omop.death"):
        problems.append("death.person_id is not unique.")
    required = scalar(
        connection,
        """
        SELECT count(*) FROM omop.person
        WHERE person_id IS NULL OR gender_concept_id IS NULL OR year_of_birth IS NULL
           OR race_concept_id IS NULL OR ethnicity_concept_id IS NULL
        """,
    )
    if required:
        problems.append(f"PERSON required fields are null in {required} rows.")
    missing_person = scalar(
        connection,
        """
        SELECT count(*) FROM (
            SELECT person_id FROM omop.death
            UNION SELECT person_id FROM omop.visit_occurrence
            UNION SELECT person_id FROM omop.condition_occurrence
            UNION SELECT person_id FROM omop.measurement
            UNION SELECT person_id FROM omop.drug_exposure
        ) event
        LEFT JOIN omop.person ON person.person_id = event.person_id
        WHERE person.person_id IS NULL
        """,
    )
    if missing_person:
        problems.append(f"{missing_person} clinical rows have no PERSON row.")
    missing_visit = scalar(
        connection,
        """
        SELECT count(*) FROM (
            SELECT visit_occurrence_id FROM omop.condition_occurrence
            UNION ALL SELECT visit_occurrence_id FROM omop.measurement
            UNION ALL SELECT visit_occurrence_id FROM omop.drug_exposure
        ) event
        LEFT JOIN omop.visit_occurrence visit ON visit.visit_occurrence_id = event.visit_occurrence_id
        WHERE event.visit_occurrence_id IS NOT NULL AND visit.visit_occurrence_id IS NULL
        """,
    )
    if missing_visit:
        problems.append(f"{missing_visit} clinical rows point at a missing visit.")
    disagree = scalar(
        connection,
        """
        SELECT count(*) FROM (
            SELECT person_id, visit_occurrence_id FROM omop.condition_occurrence
            UNION ALL SELECT person_id, visit_occurrence_id FROM omop.measurement
            UNION ALL SELECT person_id, visit_occurrence_id FROM omop.drug_exposure
        ) event
        JOIN omop.visit_occurrence visit ON visit.visit_occurrence_id = event.visit_occurrence_id
        WHERE event.person_id <> visit.person_id
        """,
    )
    if disagree:
        problems.append(f"{disagree} clinical rows belong to a different patient than their visit.")
    concept_checks = (
        ("condition_occurrence", "condition_concept_id", "Condition"),
        ("measurement", "measurement_concept_id", "Measurement"),
        ("measurement", "unit_concept_id", "Unit"),
        ("drug_exposure", "drug_concept_id", "Drug"),
        ("drug_exposure", "route_concept_id", "Route"),
    )
    for table, column, domain in concept_checks:
        invalid = scalar(
            connection,
            f"""
            SELECT count(*) FROM omop.{table} event
            JOIN omop.concept ON concept.concept_id = event.{column}
            WHERE event.{column} <> 0 AND (
                concept.domain_id IS DISTINCT FROM %s
                OR concept.standard_concept IS DISTINCT FROM 'S'
                OR concept.invalid_reason IS NOT NULL
                OR concept.valid_start_date > %s OR concept.valid_end_date < %s
            )
            """,
            (domain, EVALUATION_DATE, EVALUATION_DATE),
        )
        if invalid:
            problems.append(f"{table}.{column} has {invalid} values that are not current standard {domain} concepts.")
    problems.extend(concept_reference_problems(connection))
    problems.extend(required_field_problems(connection))
    problems.extend(identifier_zero_problems(connection))
    problems.extend(datetime_problems(connection))
    reversed_dates = scalar(
        connection,
        """
        SELECT
            (SELECT count(*) FROM omop.visit_occurrence WHERE visit_end_date < visit_start_date) +
            (SELECT count(*) FROM omop.drug_exposure WHERE drug_exposure_end_date < drug_exposure_start_date)
        """,
    )
    if reversed_dates:
        problems.append(f"{reversed_dates} rows have an end date before the start date.")
    null_zero = scalar(
        connection,
        """
        SELECT count(*) FROM omop.person
        WHERE gender_concept_id IS NULL OR location_id = 0 OR provider_id = 0 OR care_site_id = 0
        """,
    )
    if null_zero:
        problems.append("A required concept is null or an unknown identifier was stored as 0.")
    zero_rows = scalar(
        connection,
        """
        SELECT count(*) FROM omop.concept
        WHERE concept_id = 0 AND concept_name = 'No matching concept'
        """,
    )
    if zero_rows != 1:
        problems.append("concept_id 0 is not the single loaded 'No matching concept' row.")
    return problems


CLINICAL_TABLES = tuple(filename[:-4].lower() for filename in CLINICAL_FILES)
SOURCE_CONCEPTS = (
    ("person", "gender_source_concept_id"),
    ("person", "race_source_concept_id"),
    ("person", "ethnicity_source_concept_id"),
    ("visit_occurrence", "visit_source_concept_id"),
    ("condition_occurrence", "condition_source_concept_id"),
    ("measurement", "measurement_source_concept_id"),
    ("measurement", "unit_source_concept_id"),
    ("drug_exposure", "drug_source_concept_id"),
    ("death", "cause_source_concept_id"),
)
ZERO_IDENTIFIERS = (
    ("person", "location_id"),
    ("person", "provider_id"),
    ("person", "care_site_id"),
    ("visit_occurrence", "provider_id"),
    ("visit_occurrence", "care_site_id"),
    ("visit_occurrence", "preceding_visit_occurrence_id"),
    ("condition_occurrence", "provider_id"),
    ("condition_occurrence", "visit_occurrence_id"),
    ("condition_occurrence", "visit_detail_id"),
    ("measurement", "provider_id"),
    ("measurement", "visit_occurrence_id"),
    ("measurement", "visit_detail_id"),
    ("measurement", "measurement_event_id"),
    ("drug_exposure", "provider_id"),
    ("drug_exposure", "visit_occurrence_id"),
    ("drug_exposure", "visit_detail_id"),
)
DATETIME_PAIRS = (
    ("visit_occurrence", "visit_start_datetime", "visit_start_date"),
    ("visit_occurrence", "visit_end_datetime", "visit_end_date"),
    ("condition_occurrence", "condition_start_datetime", "condition_start_date"),
    ("condition_occurrence", "condition_end_datetime", "condition_end_date"),
    ("measurement", "measurement_datetime", "measurement_date"),
    ("drug_exposure", "drug_exposure_start_datetime", "drug_exposure_start_date"),
    ("drug_exposure", "drug_exposure_end_datetime", "drug_exposure_end_date"),
    ("death", "death_datetime", "death_date"),
)


def _identifier(name: str) -> str:
    if not name.replace("_", "").isalnum() or not name.islower():
        raise RuntimeError(f"Unexpected SQL identifier {name}.")
    return name


def concept_reference_problems(connection) -> list[str]:
    """Every populated concept id must exist. Source concepts need not be standard or current."""
    problems = []
    checked = set(SOURCE_CONCEPTS)
    for table in CLINICAL_TABLES:
        for column in table_columns(connection, table):
            if column.endswith("concept_id"):
                checked.add((table, column))
    for table, column in sorted(checked):
        table = _identifier(table)
        column = _identifier(column)
        absent = scalar(
            connection,
            f"""
            SELECT count(*) FROM omop.{table} event
            LEFT JOIN omop.concept ON concept.concept_id = event.{column}
            WHERE event.{column} IS NOT NULL AND event.{column} <> 0 AND concept.concept_id IS NULL
            """,
        )
        if absent:
            problems.append(f"{table}.{column} has {absent} non-zero ids absent from CONCEPT.")
    return problems


def required_field_problems(connection) -> list[str]:
    problems = []
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'omop' AND table_name = ANY(%s) AND is_nullable = 'NO'
            ORDER BY table_name, ordinal_position
            """,
            (list(CLINICAL_TABLES),),
        )
        columns = cursor.fetchall()
    for table, column in columns:
        table = _identifier(table)
        column = _identifier(column)
        missing = scalar(connection, f"SELECT count(*) FROM omop.{table} WHERE {column} IS NULL")
        if missing:
            problems.append(f"{table}.{column} is required and is SQL NULL in {missing} rows.")
    return problems


def identifier_zero_problems(connection) -> list[str]:
    problems = []
    for table, column in ZERO_IDENTIFIERS:
        table = _identifier(table)
        column = _identifier(column)
        zeros = scalar(connection, f"SELECT count(*) FROM omop.{table} WHERE {column} = 0")
        if zeros:
            problems.append(f"{table}.{column} uses 0 in {zeros} rows. An unknown identifier is SQL NULL.")
    return problems


def datetime_problems(connection) -> list[str]:
    problems = []
    for table, clock, day in DATETIME_PAIRS:
        table = _identifier(table)
        clock = _identifier(clock)
        day = _identifier(day)
        mismatch = scalar(
            connection,
            f"SELECT count(*) FROM omop.{table} WHERE {clock} IS NOT NULL AND {clock}::date <> {day}",
        )
        if mismatch:
            problems.append(f"{table}.{clock} disagrees with {day} in {mismatch} rows.")
    birth = scalar(
        connection,
        """
        SELECT count(*) FROM omop.person
        WHERE birth_datetime IS NOT NULL AND (
            EXTRACT(YEAR FROM birth_datetime) <> year_of_birth
            OR month_of_birth IS NULL OR day_of_birth IS NULL
            OR EXTRACT(MONTH FROM birth_datetime) <> month_of_birth
            OR EXTRACT(DAY FROM birth_datetime) <> day_of_birth
        )
        """,
    )
    if birth:
        problems.append(f"person.birth_datetime disagrees with the birth date parts in {birth} rows.")
    return problems


def concept_null_and_zero(connection) -> list[str]:
    """Report the distinction. concept_id 0 and SQL NULL are both legitimate and are not failures."""
    lines = []
    for table in CLINICAL_TABLES:
        for column in table_columns(connection, table):
            if not column.endswith("concept_id"):
                continue
            table_name = _identifier(table)
            column_name = _identifier(column)
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT count(*) FILTER (WHERE {column_name} IS NULL),
                           count(*) FILTER (WHERE {column_name} = 0)
                    FROM omop.{table_name}
                    """
                )
                nulls, zeros = cursor.fetchone()
            lines.append(f"{table_name}.{column_name}: SQL NULL {nulls}, concept_id 0 {zeros}")
    return lines


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _same_cell(csv_value: str, database_value) -> bool:
    if isinstance(database_value, Decimal):
        if csv_value == "":
            return False
        return Decimal(csv_value) == database_value
    return csv_value == _cell(database_value)


def compare_clinical(connection) -> list[str]:
    """Compare each loaded clinical value with the exported CSV. Nothing is rewritten."""
    problems = []
    for filename in CLINICAL_FILES:
        table = filename[:-4].lower()
        columns = table_columns(connection, table)
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("SELECT {} FROM {}.{} ORDER BY {}").format(
                    sql.SQL(", ").join(sql.Identifier(column) for column in columns),
                    sql.Identifier(SCHEMA),
                    sql.Identifier(table),
                    sql.Identifier(columns[0]),
                )
            )
            database_rows = cursor.fetchall()
        with (OUTPUT_DIR / filename).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            csv_rows = list(reader)
        if len(csv_rows) != len(database_rows):
            problems.append(f"{filename} has {len(csv_rows)} rows and {SCHEMA}.{table} has {len(database_rows)}.")
            continue
        csv_rows.sort(key=lambda row: int(row[columns[0]]))
        mismatches = []
        for csv_row, database_row in zip(csv_rows, database_rows):
            for column, database_value in zip(columns, database_row):
                if not _same_cell(csv_row[column], database_value):
                    mismatches.append(f"{column} CSV {csv_row[column]!r} database {_cell(database_value)!r}")
                    if len(mismatches) >= 5:
                        break
            if len(mismatches) >= 5:
                break
        if mismatches:
            problems.append(f"{table} does not match {filename}: " + "; ".join(mismatches))
    return problems


def write_report(settings: dict, version: str, counts: dict, durations: dict, applied: dict, failed: dict, problems: list[str], cdm_source: dict) -> None:
    lines = [
        "# Database load report",
        "",
        "## PostgreSQL environment",
        f"- Server version: {version}",
        f"- Host: {settings['host']}:{settings['port']}",
        f"- User: {settings['user']}",
        f"- Database: {DATABASE_NAME}",
        "- Schemas: omop, results",
        "- Other databases on this server were not opened or modified.",
        "- The password is not recorded here.",
        "",
        "## Official DDL",
        f"- OHDSI/CommonDataModel {CDM_TAG}",
        f"- Commit: {CDM_COMMIT}",
        "- Files: OMOPCDM_postgresql_5.4_ddl.sql, primary keys, constraints, and indices.",
        "",
        "## Vocabulary package",
        f"- SHA-256: {VOCABULARY_SHA256}",
        "- The previous vocabulary package without RxNorm was not used.",
        "",
        "## Row counts",
    ]
    for name, count in counts.items():
        duration = durations.get(name)
        timing = "" if duration is None else f", {duration:.1f} seconds"
        lines.append(f"- {name}: {count}{timing}")
    lines.extend(["", "## Constraints and indexes"])
    for filename, items in failed.items():
        lines.append(f"- {filename}: {len(applied[filename])} applied, {len(items)} not applied")
        for item in items:
            lines.append(f"  - {item}")
    lines.extend(["", "## Validation"])
    if problems:
        for problem in problems:
            lines.append(f"- {problem}")
    else:
        lines.append("- All independent database checks passed.")
    lines.extend(["", "## CDM_SOURCE"])
    for key, value in cdm_source.items():
        lines.append(f"- {key}: {value}")
    vocabulary_version = cdm_source.get("vocabulary_version", "")
    lines.extend([
        "",
        "## Metadata decisions",
        "- cdm_holder is BDC_OMOP. The source files do not name a data-owning institution.",
        "- source_release_date is an administrative placeholder. It uses the CDM build date because the source files do not contain the hospital extraction date. It is not that extraction date.",
        f"- cdm_version is {CDM_VERSION}. This is the clinical model version.",
        f"- cdm_version_concept_id is {CDM_VERSION_CONCEPT_ID}, verified in the loaded CONCEPT table as OMOP CDM Version 5.4.3.",
        f"- vocabulary_version is {vocabulary_version}. It comes from vocabulary.vocabulary_id = 'None', not from vocabulary_id = 'CDM'.",
        f"- Local PostgreSQL compatibility constraint: {UNIQUE_VOCABULARY_CONSTRAINT} on omop.vocabulary(vocabulary_id).",
        "",
        "## Out-of-scope tables",
        "- OBSERVATION_PERIOD, PROVIDER, CARE_SITE, and LOCATION remain empty. They were not invented.",
        "- CONCEPT_METADATA, CONCEPT_RELATIONSHIP_METADATA, and PACK_CONTENT are present in the Athena package. They are not tables in the official CDM v5.4.3 DDL, so they were not loaded into omop.",
        "- Lineage and data-quality files remain CSV files. They were not added to the official CDM tables.",
        "",
        "## Loading limitations",
        "- No official constraint was removed. A statement that PostgreSQL rejected is listed above with its error.",
        "- No source row was deleted to make a constraint pass.",
        "- Text values longer than an official varchar limit stop the load. They are not truncated.",
        "- A failed primary key, index, or foreign key stops the load with a non-zero exit code.",
        "",
    ])
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def ensure_database(settings: dict) -> None:
    connection = connect(settings, "postgres")
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DATABASE_NAME,))
            exists = cursor.fetchone() is not None
        if not exists:
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE_NAME)))
            return True
    finally:
        connection.close()
    existing = connect(settings, DATABASE_NAME)
    try:
        with existing.cursor() as cursor:
            cursor.execute(
                """
                SELECT table_schema, table_name
                FROM information_schema.tables
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                """
            )
            tables = cursor.fetchall()
        if not tables:
            return False
        with existing.cursor() as cursor:
            cursor.execute("SELECT to_regclass('omop.cdm_source')")
            present = cursor.fetchone()[0]
            abbreviation = None
            if present:
                cursor.execute("SELECT cdm_source_abbreviation FROM omop.cdm_source")
                row = cursor.fetchone()
                abbreviation = None if row is None else row[0]
        if abbreviation == "BDC":
            raise SystemExit("bdc_omop already contains this project. It was not overwritten.")
        raise SystemExit("bdc_omop already contains tables that do not belong to this project. Nothing was changed.")
    finally:
        existing.close()


def drop_incomplete_database(settings: dict) -> None:
    """Remove bdc_omop only when this run created it and the load did not finish."""
    admin = connect(settings, "postgres")
    admin.autocommit = True
    try:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(DATABASE_NAME)))
    finally:
        admin.close()


def validate_existing() -> int:
    """Run the checks against bdc_omop. This does not create, load, or change tables."""
    settings = connection_settings()
    connection = connect(settings, DATABASE_NAME)
    try:
        digest = vocabulary_sha256(vocabulary_zip())
        print(f"Vocabulary SHA-256 verified: {digest}", flush=True)
        problems = validate(connection)
        problems.extend(compare_clinical(connection))
        print("Concept NULL and zero counts:", flush=True)
        for line in concept_null_and_zero(connection):
            print(line, flush=True)
        if problems:
            print("Validation differences:", flush=True)
            for problem in problems:
                print(problem, flush=True)
            return 1
        print("Database validation passed.", flush=True)
        return 0
    finally:
        connection.close()


def main() -> int:
    if "--validate-only" in sys.argv:
        return validate_existing()

    # Database connection
    settings = connection_settings()
    created = ensure_database(settings)
    connection = connect(settings, DATABASE_NAME)
    counts = {}
    durations = {}
    applied = {}
    failed = {}
    finished = False
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET maintenance_work_mem = '1GB'")
            cursor.execute("SET work_mem = '256MB'")
            cursor.execute("CREATE SCHEMA IF NOT EXISTS omop")
            cursor.execute("CREATE SCHEMA IF NOT EXISTS results")
            cursor.execute("SELECT version()")
            version = cursor.fetchone()[0]
        connection.commit()
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'omop'")
            if cursor.fetchone()[0]:
                raise SystemExit("Schema omop already has tables. Nothing was overwritten.")

        # Create OMOP tables
        print("Creating official CDM tables.", flush=True)
        for statement in sql_statements("OMOPCDM_postgresql_5.4_ddl.sql"):
            with connection.cursor() as cursor:
                cursor.execute(statement)
        connection.commit()

        # Load Athena vocabularies
        archive_path = vocabulary_zip()
        print(f"Vocabulary SHA-256 verified: {vocabulary_sha256(archive_path)}", flush=True)
        with zipfile.ZipFile(archive_path) as archive:
            names = set(archive.namelist())
            missing = [name for name in VOCABULARY_FILES if name not in names]
            if missing:
                raise RuntimeError(f"The vocabulary package is missing {missing}.")
            for filename in EXTRA_VOCABULARY_FILES:
                if filename not in names:
                    raise RuntimeError(f"Expected extra vocabulary file {filename} was not in the package.")
            for filename in VOCABULARY_FILES:
                print(f"Loading {filename}.", flush=True)
                started = time.perf_counter()
                loaded, source_rows = copy_vocabulary(connection, archive, filename)
                durations[filename] = time.perf_counter() - started
                counts[filename] = f"source {source_rows}, loaded {loaded}"
                print(f"{filename}: {counts[filename]} in {durations[filename]:.1f}s", flush=True)
                if loaded != source_rows:
                    raise RuntimeError(f"{filename} loaded {loaded} rows from {source_rows} source rows.")

        # Load clinical tables
        for filename in CLINICAL_FILES:
            table = filename[:-4].lower()
            print(f"Loading {filename}.", flush=True)
            started = time.perf_counter()
            loaded, source_rows = copy_csv(connection, table, OUTPUT_DIR / filename)
            durations[filename] = time.perf_counter() - started
            counts[filename] = f"source {source_rows}, loaded {loaded}"
            print(f"{filename}: {counts[filename]} in {durations[filename]:.1f}s", flush=True)
            if loaded != source_rows:
                raise RuntimeError(f"{filename} loaded {loaded} rows from {source_rows} source rows.")

        # Populate CDM_SOURCE
        insert_cdm_source(connection)
        counts["cdm_source"] = scalar(connection, "SELECT count(*) FROM omop.cdm_source")

        # Apply primary keys and indexes
        for filename in (
            "OMOPCDM_postgresql_5.4_primary_keys.sql",
            "OMOPCDM_postgresql_5.4_indices.sql",
        ):
            print(f"Applying {filename}.", flush=True)
            applied[filename], failed[filename] = apply_statements(connection, filename)
            print(
                f"{filename}: {len(applied[filename])} applied, {len(failed[filename])} not applied.",
                flush=True,
            )

        # PostgreSQL needs UNIQUE(vocabulary_id) before two official foreign keys
        print("Ensuring vocabulary_id uniqueness.", flush=True)
        unique_status = ensure_vocabulary_unique(connection)
        print(f"{UNIQUE_VOCABULARY_CONSTRAINT}: {unique_status}", flush=True)
        counts[UNIQUE_VOCABULARY_CONSTRAINT] = unique_status

        # Apply foreign key constraints
        constraints_file = "OMOPCDM_postgresql_5.4_constraints.sql"
        print(f"Applying {constraints_file}.", flush=True)
        applied[constraints_file], failed[constraints_file] = apply_statements(connection, constraints_file)
        print(
            f"{constraints_file}: {len(applied[constraints_file])} applied, "
            f"{len(failed[constraints_file])} not applied.",
            flush=True,
        )

        constraint_problems = []
        for filename, items in failed.items():
            if items:
                constraint_problems.append(f"{filename}: {len(items)} statements were not applied.")
                for item in items:
                    constraint_problems.append(f"  {item}")
        if len(applied.get("OMOPCDM_postgresql_5.4_primary_keys.sql", [])) != EXPECTED_PRIMARY_KEYS:
            constraint_problems.append(
                "Expected "
                f"{EXPECTED_PRIMARY_KEYS} primary keys, "
                f"applied {len(applied.get('OMOPCDM_postgresql_5.4_primary_keys.sql', []))}."
            )
        if len(applied.get("OMOPCDM_postgresql_5.4_indices.sql", [])) != EXPECTED_INDEXES:
            constraint_problems.append(
                "Expected "
                f"{EXPECTED_INDEXES} indexes, "
                f"applied {len(applied.get('OMOPCDM_postgresql_5.4_indices.sql', []))}."
            )
        if len(applied.get(constraints_file, [])) != EXPECTED_FOREIGN_KEYS:
            constraint_problems.append(
                "Expected "
                f"{EXPECTED_FOREIGN_KEYS} foreign keys, "
                f"applied {len(applied.get(constraints_file, []))}."
            )

        # Validate database contents
        problems = validate(connection)
        problems.extend(compare_clinical(connection))
        problems.extend(constraint_problems)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT cdm_source_name, cdm_source_abbreviation, cdm_holder, source_release_date,
                       cdm_release_date, cdm_version, cdm_version_concept_id, vocabulary_version
                FROM omop.cdm_source
                """
            )
            row = cursor.fetchone()
        cdm_source = {
            "cdm_source_name": row[0],
            "cdm_source_abbreviation": row[1],
            "cdm_holder": row[2],
            "source_release_date": row[3],
            "cdm_release_date": row[4],
            "cdm_version": row[5],
            "cdm_version_concept_id": row[6],
            "vocabulary_version": row[7],
        }
        write_report(settings, version, counts, durations, applied, failed, problems, cdm_source)
        finished = True
        print(f"Wrote {REPORT_PATH}", flush=True)
        if problems:
            print("Validation or constraint failures:", flush=True)
            for problem in problems:
                print(problem, flush=True)
            return 1
        print("Database validation passed.", flush=True)
        return 0
    finally:
        connection.close()
        if created and not finished:
            drop_incomplete_database(settings)


if __name__ == "__main__":
    sys.exit(main())
