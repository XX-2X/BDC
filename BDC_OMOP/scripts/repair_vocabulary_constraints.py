"""Add the vocabulary uniqueness PostgreSQL needs for two official foreign keys.

The official CDM v5.4.3 primary-key script does not declare a unique constraint
on vocabulary.vocabulary_id. The two official foreign keys stay in the official
file. This script does not edit that file, does not reload data, and does not
open any database other than bdc_omop.

The password comes from PGHOST, PGPORT, PGUSER, and PGPASSWORD. It is not stored.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from postgres_load import connect, connection_settings, sql_statements

DATABASE_NAME = "bdc_omop"
PENDING = (
    "fpk_concept_vocabulary_id",
    "fpk_source_to_concept_map_target_vocabulary_id",
)
UNIQUE_NAME = "uq_vocabulary_vocabulary_id"


def official_statement(name: str) -> str:
    matches = [statement for statement in sql_statements("OMOPCDM_postgresql_5.4_constraints.sql") if name in statement]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one official statement for {name}, found {len(matches)}.")
    return matches[0]


def main() -> int:
    connection = connect(connection_settings(), DATABASE_NAME)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            if cursor.fetchone()[0] != DATABASE_NAME:
                raise RuntimeError("The connection is not the project database. Nothing was changed.")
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
        print(f"vocabulary rows {rows}, distinct vocabulary_id {distinct}, null vocabulary_id {nulls}")
        print(f"concept rows with a missing vocabulary_id: {missing}")
        if rows != distinct or nulls or missing:
            raise RuntimeError("vocabulary_id is not a safe unique key. No constraint was added.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_constraint WHERE conname = %s", (UNIQUE_NAME,))
            exists = cursor.fetchone() is not None
        if not exists:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    ALTER TABLE omop.vocabulary
                    ADD CONSTRAINT uq_vocabulary_vocabulary_id UNIQUE (vocabulary_id)
                    """
                )
            connection.commit()
            print("Added uq_vocabulary_vocabulary_id.")
        else:
            print("uq_vocabulary_vocabulary_id already exists.")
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
                ([UNIQUE_NAME, *PENDING],),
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
