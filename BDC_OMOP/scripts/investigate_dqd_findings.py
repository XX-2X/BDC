"""Read-only investigation of the DQD findings selected for follow-up.

This script does not update clinical tables, vocabulary rows, or DQD results.
"""

import csv
import json
import os
import sys
from collections import Counter

import psycopg2


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON_PATH = os.path.join(ROOT, "documentation", "dqd", "dqd_results.json")
FAILED_PATH = os.path.join(ROOT, "documentation", "dqd", "dqd_failed_and_errors.csv")
LINEAGE_PATH = os.path.join(ROOT, "data", "output", "measurement_lineage.csv")
SQL_DIR = os.path.join(ROOT, "documentation", "dqd", "investigation_sql")


def connect():
    connection = psycopg2.connect(
        host=os.environ["PGHOST"],
        port=os.environ["PGPORT"],
        dbname="bdc_omop",
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
    )
    connection.set_client_encoding("UTF8")
    connection.set_session(readonly=True, autocommit=True)
    return connection


def query(cursor, sql, params=None):
    cursor.execute(sql, params)
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def print_rows(title, rows):
    print(f"\n== {title} ==")
    if not rows:
        print("(none)")
        return
    for row in rows:
        print(row)


def save_check_sql(checks):
    os.makedirs(SQL_DIR, exist_ok=True)
    wanted = {
        "field_sourcevaluecompleteness_measurement_measurement_source_value": "source_value_completeness.sql",
        "field_fkclass_drug_strength_ingredient_concept_id": "drug_strength_fk_class.sql",
    }
    saved = []
    for check in checks:
        name = check.get("checkName", "")
        table = check.get("cdmTableName", "")
        field = check.get("cdmFieldName", "")
        concept = check.get("conceptId")
        check_id = str(check.get("checkId", ""))
        filename = wanted.get(check_id)
        if filename is None and name == "plausibleUnitConceptIds" and concept in (3009542, 3003338, 3001604):
            filename = f"plausible_unit_{concept}.sql"
        if filename is None:
            continue
        query_text = check.get("queryText") or ""
        path = os.path.join(SQL_DIR, filename)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(query_text)
            if query_text and not query_text.endswith("\n"):
                handle.write("\n")
        saved.append((check_id, table, field, concept, filename, len(query_text)))
    print("\n== Saved check SQL ==")
    for item in saved:
        print(item)


def classify_failures():
    with open(FAILED_PATH, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    print(f"\n== Failed or error rows: {len(rows)} ==")
    errors = [row for row in rows if row["isError"] == "1"]
    failed = [row for row in rows if row["failed"] == "1" and row["isError"] != "1"]
    print(f"threshold failures {len(failed)}; sql errors {len(errors)}")
    print("error tables", Counter(row["cdmTableName"] for row in errors))
    print("failure check names", Counter(row["checkName"] for row in failed))
    groups = Counter((row["checkName"], row["cdmTableName"], row["cdmFieldName"], row["category"]) for row in failed)
    print("\n== Threshold failure groups ==")
    for key, count in sorted(groups.items(), key=lambda item: (-item[1], item[0])):
        print(count, key)


def lineage_for(concept_id):
    rows = []
    with open(LINEAGE_PATH, encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["standard_concept_id"] == str(concept_id):
                rows.append(row)
    return rows


def summarize_lineage(concept_id):
    rows = lineage_for(concept_id)
    print(f"\n== Lineage concept {concept_id}: {len(rows)} rows ==")
    print("hospitals", Counter(row["hospital"] for row in rows))
    print("codes", Counter((row["hospital"], row["laboratory_code"], row["description"], row["unit"]) for row in rows))
    return rows


def main():
    classify_failures()
    with open(JSON_PATH, encoding="utf-8") as handle:
        payload = json.load(handle)
    save_check_sql(payload["CheckResults"])

    connection = connect()
    cursor = connection.cursor()
    cursor.execute("SELECT current_database()")
    print("\n== database ==", cursor.fetchone()[0])

    print_rows(
        "clinical counts",
        query(
            cursor,
            """
            SELECT 'person' AS table_name, COUNT(*) AS n FROM omop.person
            UNION ALL SELECT 'death', COUNT(*) FROM omop.death
            UNION ALL SELECT 'visit_occurrence', COUNT(*) FROM omop.visit_occurrence
            UNION ALL SELECT 'condition_occurrence', COUNT(*) FROM omop.condition_occurrence
            UNION ALL SELECT 'measurement', COUNT(*) FROM omop.measurement
            UNION ALL SELECT 'drug_exposure', COUNT(*) FROM omop.drug_exposure
            """,
        ),
    )

    concepts = (3009542, 3003338, 3001604, 8554, 44777604, 8636, 8713, 8753, 8848, 8961, 9444)
    print_rows(
        "concepts",
        query(
            cursor,
            """
            SELECT concept_id, concept_name, domain_id, vocabulary_id, concept_class_id,
                   standard_concept, concept_code, invalid_reason
            FROM omop.concept
            WHERE concept_id = ANY(%s)
            ORDER BY concept_id
            """,
            (list(concepts),),
        ),
    )

    for concept_id in (3009542, 3003338, 3001604):
        summarize_lineage(concept_id)
        print_rows(
            f"measurement {concept_id}",
            query(
                cursor,
                """
                SELECT unit_concept_id, unit_source_value, COUNT(*) AS n,
                       MIN(value_as_number) AS min_value,
                       PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY value_as_number) AS median_value,
                       MAX(value_as_number) AS max_value,
                       MIN(range_low) AS min_low, MAX(range_low) AS max_low,
                       MIN(range_high) AS min_high, MAX(range_high) AS max_high
                FROM omop.measurement
                WHERE measurement_concept_id = %s
                GROUP BY unit_concept_id, unit_source_value
                ORDER BY n DESC
                """,
                (concept_id,),
            ),
        )

    print_rows(
        "monocyte violations",
        query(
            cursor,
            """
            SELECT measurement_id, person_id, measurement_source_value, value_source_value,
                   value_as_number, unit_source_value, unit_concept_id, range_low, range_high
            FROM omop.measurement
            WHERE measurement_concept_id = 3001604
              AND unit_concept_id IS NOT NULL
              AND unit_concept_id NOT IN (8848, 8961, 9444, 0)
            ORDER BY measurement_id
            """,
        ),
    )

    print_rows(
        "source value completeness",
        query(
            cursor,
            """
            SELECT
                COUNT(*) AS measurement_rows,
                COUNT(measurement_source_value) AS non_null_source_values,
                COUNT(*) FILTER (WHERE measurement_source_value IS NULL) AS null_source_values,
                COUNT(*) FILTER (WHERE btrim(measurement_source_value) = '') AS blank_source_values,
                COUNT(DISTINCT measurement_source_value)
                    + COUNT(DISTINCT CASE WHEN measurement_source_value IS NULL THEN 1 END) AS dqd_denominator,
                (
                    SELECT COUNT(*)
                    FROM (
                        SELECT DISTINCT measurement_source_value
                        FROM omop.measurement
                        WHERE measurement_concept_id = 0
                    ) violated
                ) AS dqd_numerator
            FROM omop.measurement
            """,
        ),
    )
    print_rows(
        "unmapped source values by hospital prefix",
        query(
            cursor,
            """
            SELECT LEFT(measurement_source_value, 3) AS prefix, COUNT(DISTINCT measurement_source_value) AS codes,
                   COUNT(*) AS rows
            FROM omop.measurement
            WHERE measurement_concept_id = 0
            GROUP BY 1
            ORDER BY rows DESC
            """,
        ),
    )
    print_rows(
        "source values that are both mapped and unmapped",
        query(
            cursor,
            """
            SELECT COUNT(*) AS mixed_source_values
            FROM (
                SELECT measurement_source_value
                FROM omop.measurement
                GROUP BY measurement_source_value
                HAVING COUNT(*) FILTER (WHERE measurement_concept_id = 0) > 0
                   AND COUNT(*) FILTER (WHERE measurement_concept_id <> 0) > 0
            ) mixed
            """,
        ),
    )

    print_rows(
        "drug strength classes",
        query(
            cursor,
            """
            SELECT co.concept_class_id, COUNT(*) AS rows, COUNT(DISTINCT d.ingredient_concept_id) AS concepts
            FROM omop.drug_strength d
            LEFT JOIN omop.concept co ON d.ingredient_concept_id = co.concept_id
            WHERE co.concept_id IS DISTINCT FROM 0
              AND co.concept_class_id IS DISTINCT FROM 'Ingredient'
            GROUP BY co.concept_class_id
            ORDER BY rows DESC
            """,
        ),
    )
    print_rows(
        "drug strength example concepts",
        query(
            cursor,
            """
            SELECT co.concept_id, co.concept_name, co.concept_class_id, co.vocabulary_id,
                   co.standard_concept, COUNT(*) AS rows
            FROM omop.drug_strength d
            JOIN omop.concept co ON d.ingredient_concept_id = co.concept_id
            WHERE co.concept_id <> 0
              AND co.concept_class_id <> 'Ingredient'
            GROUP BY co.concept_id, co.concept_name, co.concept_class_id, co.vocabulary_id, co.standard_concept
            ORDER BY rows DESC
            LIMIT 15
            """,
        ),
    )

    cursor.close()
    connection.close()


if __name__ == "__main__":
    main()
