"""Update the 174 approved measurement values already produced by the ETL.

The official table is compared with MEASUREMENT.csv inside one transaction.
Only value_as_number and unit_concept_id may change, and only on the rows
selected by laboratory_unit_conversion.csv. Athena is not reloaded.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
from psycopg2 import sql

sys.path.insert(0, str(Path(__file__).resolve().parent))

from measurement import CONVERSION_PATH, convert_number
from postgres_load import DATABASE_NAME, OUTPUT_DIR, connect, connection_settings, table_columns

MEASUREMENT_PATH = OUTPUT_DIR / "MEASUREMENT.csv"
ALLOWED_CHANGES = {"value_as_number", "unit_concept_id"}


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _same(csv_value: str, database_value) -> bool:
    if isinstance(database_value, Decimal):
        return csv_value != "" and Decimal(csv_value) == database_value
    return csv_value == _text(database_value)


def main() -> int:
    rules = pd.read_csv(CONVERSION_PATH, dtype=str, keep_default_na=False)
    approved = {}
    for rule in rules.to_dict(orient="records"):
        approved[(rule["measurement_concept_id"], rule["original_unit_concept_id"])] = rule
    if len(approved) != 2:
        raise SystemExit("The conversion dictionary does not contain exactly two rules.")

    csv_frame = pd.read_csv(MEASUREMENT_PATH, dtype=str, keep_default_na=False)
    settings = connection_settings()
    connection = connect(settings, DATABASE_NAME)
    try:
        columns = table_columns(connection, "measurement")
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            if cursor.fetchone()[0] != DATABASE_NAME:
                raise SystemExit("The connection is not bdc_omop. Nothing was updated.")
            before = {}
            for table, key in (
                ("person", "person_id"),
                ("death", "person_id"),
                ("visit_occurrence", "visit_occurrence_id"),
                ("condition_occurrence", "condition_occurrence_id"),
                ("drug_exposure", "drug_exposure_id"),
            ):
                cursor.execute(
                    sql.SQL("SELECT md5(string_agg(t::text, ',' ORDER BY {})) FROM {}.{} AS t").format(
                        sql.Identifier(key),
                        sql.Identifier("omop"),
                        sql.Identifier(table),
                    )
                )
                before[table] = cursor.fetchone()[0]
            cursor.execute(
                sql.SQL("SELECT {} FROM omop.measurement ORDER BY measurement_id").format(
                    sql.SQL(", ").join(sql.Identifier(column) for column in columns)
                )
            )
            database_rows = cursor.fetchall()
        csv_rows = sorted(csv_frame.to_dict(orient="records"), key=lambda row: int(row["measurement_id"]))
        if len(csv_rows) != len(database_rows):
            raise SystemExit("MEASUREMENT.csv and omop.measurement have different row counts. Nothing was updated.")

        updates = []
        for csv_row, database_row in zip(csv_rows, database_rows):
            database = dict(zip(columns, database_row))
            if str(database["measurement_id"]) != csv_row["measurement_id"]:
                raise SystemExit("measurement_id values do not match. Nothing was updated.")
            changed = [
                column for column in columns
                if not _same(csv_row[column], database[column])
            ]
            if not changed:
                continue
            if any(column not in ALLOWED_CHANGES for column in changed):
                raise SystemExit(
                    f"measurement_id {csv_row['measurement_id']} differs outside the approved fields: {changed}. Nothing was updated."
                )
            rule = approved.get((str(database["measurement_concept_id"]), _text(database["unit_concept_id"])))
            if rule is None:
                raise SystemExit(
                    f"measurement_id {csv_row['measurement_id']} is not one of the two approved rules. Nothing was updated."
                )
            expected_value = convert_number(_text(database["value_as_number"]), rule["conversion_factor"], rule["conversion_offset"])
            if Decimal(csv_row["value_as_number"]) != Decimal(expected_value) or csv_row["unit_concept_id"] != rule["target_unit_concept_id"]:
                raise SystemExit(
                    f"measurement_id {csv_row['measurement_id']} does not match its conversion rule. Nothing was updated."
                )
            if csv_row["value_source_value"] != _text(database["value_source_value"]):
                raise SystemExit(f"measurement_id {csv_row['measurement_id']} would change the source value. Nothing was updated.")
            updates.append((
                Decimal(csv_row["value_as_number"]),
                int(csv_row["unit_concept_id"]),
                int(csv_row["measurement_id"]),
                rule["rule_id"],
            ))
        counts = {}
        for _value, _unit, _measurement_id, rule_id in updates:
            counts[rule_id] = counts.get(rule_id, 0) + 1
        expected_counts = {rule["rule_id"]: int(rule["expected_affected_rows"]) for rule in rules.to_dict(orient="records")}
        if counts != expected_counts or len(updates) != 174:
            raise SystemExit(f"Update counts {counts} are not the approved 89 and 85 rows. Nothing was updated.")

        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TEMP TABLE measurement_normalization (
                    measurement_id bigint PRIMARY KEY,
                    value_as_number numeric,
                    unit_concept_id integer
                ) ON COMMIT DROP
                """
            )
            cursor.executemany(
                "INSERT INTO measurement_normalization (value_as_number, unit_concept_id, measurement_id) VALUES (%s, %s, %s)",
                [(value, unit, measurement_id) for value, unit, measurement_id, _rule_id in updates],
            )
            cursor.execute(
                """
                UPDATE omop.measurement AS official
                SET value_as_number = staged.value_as_number,
                    unit_concept_id = staged.unit_concept_id
                FROM measurement_normalization AS staged
                WHERE official.measurement_id = staged.measurement_id
                """
            )
            if cursor.rowcount != 174:
                connection.rollback()
                raise SystemExit(f"The update changed {cursor.rowcount} rows. The transaction was rolled back.")
            for table, digest in before.items():
                key = {
                    "person": "person_id",
                    "death": "person_id",
                    "visit_occurrence": "visit_occurrence_id",
                    "condition_occurrence": "condition_occurrence_id",
                    "drug_exposure": "drug_exposure_id",
                }[table]
                cursor.execute(
                    sql.SQL("SELECT md5(string_agg(t::text, ',' ORDER BY {})) FROM {}.{} AS t").format(
                        sql.Identifier(key),
                        sql.Identifier("omop"),
                        sql.Identifier(table),
                    )
                )
                if cursor.fetchone()[0] != digest:
                    connection.rollback()
                    raise SystemExit(f"{table} changed. The transaction was rolled back.")
        connection.commit()
        print("Updated 174 measurements: hematocrit 89, MCHC 85.")
        print("PERSON, DEATH, VISIT_OCCURRENCE, CONDITION_OCCURRENCE, and DRUG_EXPOSURE were unchanged.")
        return 0
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
