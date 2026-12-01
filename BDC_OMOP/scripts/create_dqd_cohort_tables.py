"""Create the empty cohort tables DQD 2.9.1 looks for in the results schema.

DataQualityDashboard assigns COHORT and COHORT_DEFINITION to the results
schema. The official OMOP CDM v5.4.3 DDL creates the same tables in the CDM
schema. This script does not edit that DDL and does not add rows.
"""

import os
import sys

import psycopg2


COHORT_SQL = """
CREATE TABLE results.cohort (
    cohort_definition_id integer NOT NULL,
    subject_id integer NOT NULL,
    cohort_start_date date NOT NULL,
    cohort_end_date date NOT NULL
)
"""

COHORT_DEFINITION_SQL = """
CREATE TABLE results.cohort_definition (
    cohort_definition_id integer NOT NULL,
    cohort_definition_name varchar(255) NOT NULL,
    cohort_definition_description text NULL,
    definition_type_concept_id integer NOT NULL,
    cohort_definition_syntax text NULL,
    subject_concept_id integer NOT NULL,
    cohort_initiation_date date NULL
)
"""

FOREIGN_KEYS = (
    (
        "fpk_cohort_definition_definition_type_concept_id",
        """
        ALTER TABLE results.cohort_definition
        ADD CONSTRAINT fpk_cohort_definition_definition_type_concept_id
        FOREIGN KEY (definition_type_concept_id) REFERENCES omop.concept (concept_id)
        """,
    ),
    (
        "fpk_cohort_definition_subject_concept_id",
        """
        ALTER TABLE results.cohort_definition
        ADD CONSTRAINT fpk_cohort_definition_subject_concept_id
        FOREIGN KEY (subject_concept_id) REFERENCES omop.concept (concept_id)
        """,
    ),
)


def connect():
    missing = [name for name in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD") if not os.environ.get(name)]
    if missing:
        sys.exit("Missing connection environment variables: " + ", ".join(missing))
    connection = psycopg2.connect(
        host=os.environ["PGHOST"],
        port=os.environ["PGPORT"],
        dbname="bdc_omop",
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
    )
    connection.set_client_encoding("UTF8")
    connection.autocommit = False
    return connection


def table_exists(cursor, schema, table):
    cursor.execute(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = %s AND table_name = %s
        """,
        (schema, table),
    )
    return cursor.fetchone() is not None


def row_count(cursor, schema, table):
    cursor.execute(f"SELECT COUNT(*) FROM {schema}.{table}")
    return cursor.fetchone()[0]


def main():
    connection = connect()
    cursor = connection.cursor()
    cursor.execute("SELECT current_database()")
    database = cursor.fetchone()[0]
    if database != "bdc_omop":
        sys.exit(f"Refusing to continue. Connected database is {database}.")

    for schema, table, statement in (
        ("results", "cohort", COHORT_SQL),
        ("results", "cohort_definition", COHORT_DEFINITION_SQL),
    ):
        if table_exists(cursor, schema, table):
            count = row_count(cursor, schema, table)
            if count != 0:
                sys.exit(f"Refusing to change {schema}.{table}: it already contains {count} rows.")
            print(f"{schema}.{table} already exists and is empty.")
        else:
            cursor.execute(statement)
            print(f"Created empty {schema}.{table}.")

    for name, statement in FOREIGN_KEYS:
        cursor.execute(
            """
            SELECT 1
            FROM pg_constraint
            WHERE conname = %s
              AND conrelid = 'results.cohort_definition'::regclass
            """,
            (name,),
        )
        if cursor.fetchone():
            print(f"{name} already exists.")
        else:
            cursor.execute(statement)
            print(f"Added {name}.")

    if table_exists(cursor, "results", "dqdashboard_results"):
        if not table_exists(cursor, "results", "dqdashboard_results_baseline"):
            cursor.execute(
                """
                CREATE TABLE results.dqdashboard_results_baseline
                AS SELECT * FROM results.dqdashboard_results
                """
            )
            print("Copied results.dqdashboard_results to results.dqdashboard_results_baseline.")
        else:
            print("results.dqdashboard_results_baseline already exists and was left unchanged.")
        cursor.execute("SELECT COUNT(*) FROM results.dqdashboard_results")
        print(f"results.dqdashboard_results rows: {cursor.fetchone()[0]}")
        cursor.execute("SELECT COUNT(*) FROM results.dqdashboard_results_baseline")
        print(f"results.dqdashboard_results_baseline rows: {cursor.fetchone()[0]}")

    for table in ("cohort", "cohort_definition"):
        if table_exists(cursor, "omop", table):
            print(f"omop.{table} remains in place with {row_count(cursor, 'omop', table)} rows.")

    connection.commit()
    cursor.close()
    connection.close()
    print("Cohort tables are ready. No cohort rows were inserted.")


if __name__ == "__main__":
    main()
