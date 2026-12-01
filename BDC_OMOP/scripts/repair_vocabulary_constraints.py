"""Historical helper used during the first PostgreSQL load.

The original load applied 176 of 178 official foreign keys. The two missing
keys needed UNIQUE(vocabulary_id) on omop.vocabulary. This script added that
local uniqueness constraint and then applied the two official statements.

For a new installation, do not run this script. postgres_load.py now creates
uq_vocabulary_vocabulary_id before the official foreign keys and fails if any
required constraint cannot be applied.

This file is kept only as evidence of the earlier repair procedure.
It does not edit the official OMOP SQL files and does not open any database
other than bdc_omop.

The password comes from PGHOST, PGPORT, PGUSER, and PGPASSWORD. It is not stored.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from postgres_load import UNIQUE_VOCABULARY_CONSTRAINT, connect, connection_settings, ensure_vocabulary_unique, sql_statements

DATABASE_NAME = "bdc_omop"
PENDING = (
    "fpk_concept_vocabulary_id",
    "fpk_source_to_concept_map_target_vocabulary_id",
)


def official_statement(name: str) -> str:
    matches = [statement for statement in sql_statements("OMOPCDM_postgresql_5.4_constraints.sql") if name in statement]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one official statement for {name}, found {len(matches)}.")
    return matches[0]


def main() -> int:
    print(
        "NOTE: For a new installation use postgres_load.py only. "
        "This script remains for the historical repair path.",
        flush=True,
    )
    connection = connect(connection_settings(), DATABASE_NAME)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            if cursor.fetchone()[0] != DATABASE_NAME:
                raise RuntimeError("The connection is not the project database. Nothing was changed.")
        print(f"{UNIQUE_VOCABULARY_CONSTRAINT}: {ensure_vocabulary_unique(connection)}", flush=True)
        for name in PENDING:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 FROM pg_constraint WHERE conname = %s", (name,))
                already = cursor.fetchone() is not None
            if already:
                print(f"{name} already exists.")
                continue
            statement = official_statement(name)
            with connection.cursor() as cursor:
                cursor.execute(statement)
            connection.commit()
            print(f"Applied official statement {name}.")
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT conname, contype, convalidated, pg_get_constraintdef(oid)
                FROM pg_constraint
                WHERE conname = ANY(%s)
                ORDER BY conname
                """,
                ([UNIQUE_VOCABULARY_CONSTRAINT, *PENDING],),
            )
            found = cursor.fetchall()
        if len(found) != 3 or any(not row[2] for row in found):
            raise RuntimeError(f"Expected three validated constraints, found {found}.")
        for name, kind, validated, definition in found:
            print(f"{name} type {kind} validated {validated}: {definition}")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
