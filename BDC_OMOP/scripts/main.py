"""Run the ETL for PERSON, DEATH, VISIT_OCCURRENCE,
CONDITION_OCCURRENCE, MEASUREMENT and DRUG_EXPOSURE.

Validate the results and export the CSV files.

Run from the project root:

    python scripts/main.py
"""

# Standard Python libraries
import hashlib
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# Data processing
import pandas as pd

# OMOP table builders and validation functions
from condition_occurrence import build_condition_occurrence, validate_condition_occurrence
from drug_exposure import build_drug_exposure, validate_drug_exposure
from measurement import build_measurement, validate_measurement
from death import DEATH_COLUMNS, DEATH_SOURCES, build_death
from person import (
    PERSON_COLUMNS,
    PERSON_SOURCES,
    SOURCE_DIR,
    build_person,
    is_missing,
    parse_iso_date,
    parse_person_id,
    read_source_csv,
)
from visit_occurrence import build_visit_occurrence, validate_visit_occurrence

# Data quality checks
from data_quality import ISSUE_TYPE_ORDER, collect_visit_issues, issue_frame, load_death_index

# Athena vocabulary
from vocabulary import find_vocabulary_zip

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"

# Counts expected for the current source files. Used only as checks, never to create rows.
EXPECTED_PERSON_ROWS = 300
EXPECTED_DEATH_ROWS = 40
EXPECTED_DEATHS_BY_HOSPITAL = {"Hospital 1": 14, "Hospital 2": 11, "Hospital 3": 15}
EXPECTED_DEATH_DATETIME_ROWS = 14
EXPECTED_NULL_DEATH_DATETIME_ROWS = 26
EXPECTED_VISITS_BY_HOSPITAL = {"Hospital 1": 675, "Hospital 2": 591, "Hospital 3": 559}
EXPECTED_VISIT_ROWS = 1825
EXPECTED_WARNINGS_BY_HOSPITAL = {
    "EVENT_AFTER_DEATH": {"Hospital 1": 2446, "Hospital 2": 1630, "Hospital 3": 2306},
    "VISIT_START_AFTER_DEATH": {"Hospital 1": 61, "Hospital 2": 25, "Hospital 3": 43},
    "VISIT_END_AFTER_DEATH": {"Hospital 1": 61, "Hospital 2": 26, "Hospital 3": 43},
    "LONG_VISIT_DURATION": {"Hospital 1": 10, "Hospital 2": 5, "Hospital 3": 6},
    "LONG_GAP_BETWEEN_EVENTS": {"Hospital 1": 3, "Hospital 2": 0, "Hospital 3": 2},
}
EXPECTED_LONG_EPISODE = {
    "visit_occurrence_id": 1006738901,
    "visit_start_date": "2020-03-21",
    "visit_end_date": "2021-11-09",
    "span_days": 598,
}

BANNED_NULL_TOKENS = {"None", "nan", "NaN", "NULL", "<NA>", "NaT"}
DOCUMENTED_VOCABULARY_SHA256 = "c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248"
APPROVED_OUTPUT_SHA256 = {
    "PERSON.csv": "273b4ceee736a5e5d58196562116e35241051ad717247b518fb3e3d885c65c6d",
    "DEATH.csv": "44021f4848106e47b2f7a0f7cae0eee48ebfa19abdcab5abc0b01490b977f2b7",
    "VISIT_OCCURRENCE.csv": "c580de5d85e80bddf56589c8c4d9d1a0833e6ac3e9fb856fe8569434aec4f123",
}

# Required OMOP fields
PERSON_REQUIRED = [
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
]
DEATH_REQUIRED = ["person_id", "death_date"]

# Expected concept values according to the STTM
PERSON_CONCEPT_ZERO = ["gender_concept_id", "race_concept_id", "ethnicity_concept_id"]
PERSON_CONCEPT_NULL = [
    "race_source_concept_id",
    "ethnicity_source_concept_id",
]
DEATH_CONCEPT_NULL = [
    "death_type_concept_id",
    "cause_concept_id",
    "cause_source_concept_id",
]


def check(results: list, name: str, passed: bool, detail: str, blocking: bool = True) -> None:
    """Record a check. Expected dataset counts are regression tests and do not block export."""
    results.append({"name": name, "passed": bool(passed), "detail": detail, "blocking": blocking})


def export_table(frame: pd.DataFrame, path: Path) -> None:
    """Write nulls as empty fields, not as None, nan, or NULL."""
    path.parent.mkdir(parents=True, exist_ok=True)
    exported = frame.copy()
    for column in exported.columns:
        exported[column] = exported[column].astype("string").fillna("")
    exported.to_csv(path, index=False)


def _csv_contents_equal(left: Path, right: Path) -> bool:
    """True when two CSVs have the same columns and values. Line endings are ignored."""
    options = {"dtype": "string", "keep_default_na": False}
    return pd.read_csv(left, **options).equals(pd.read_csv(right, **options))


def _approved_content_status(temporary: Path, path: Path) -> tuple[bool, str]:
    """Classify a new approved table as identical bytes, equivalent CSV, or different data."""
    digest = _file_sha256(temporary)
    approved = APPROVED_OUTPUT_SHA256[path.name]
    if digest == approved:
        return True, f"identical file bytes {digest}"
    reference_available = path.is_file() and _file_sha256(path) == approved
    if reference_available and _csv_contents_equal(temporary, path):
        return True, (
            f"equivalent CSV contents with different serialization; "
            f"new hash {digest}; regression hash {approved}"
        )
    return False, f"actual differences in data; new hash {digest}; regression hash {approved}"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_tables(frames: list[tuple[pd.DataFrame, Path]]) -> list:
    """Validate temporary CSVs, then replace the existing outputs.

    A failed check leaves the previous files in place.
    """
    staged = []
    for frame, path in frames:
        temporary = path.with_suffix(path.suffix + ".tmp")
        export_table(frame, temporary)
        staged.append((temporary, path))
    checks = validate_exports([temporary for temporary, _path in staged])
    for temporary, path in staged:
        if path.name not in APPROVED_OUTPUT_SHA256:
            continue
        passed, detail = _approved_content_status(temporary, path)
        check(checks, f"{path.name} keeps the approved content", passed, detail)
    failed = [item for item in checks if item.get("blocking", True) and not item["passed"]]
    if failed:
        for temporary, _path in staged:
            temporary.unlink(missing_ok=True)
        return checks
    for temporary, path in staged:
        os.replace(temporary, path)
    return checks


def self_check_publish() -> None:
    """A failed export check must not replace an existing file."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "SAMPLE.csv"
        path.write_text("person_id\n1\n", encoding="utf-8")
        frame = pd.DataFrame({"person_id": ["None"]})
        checks = publish_tables([(frame, path)])
        if path.read_text(encoding="utf-8") != "person_id\n1\n":
            raise RuntimeError("A failed export replaced an existing file.")
        if not any(item.get("blocking", True) and not item["passed"] for item in checks):
            raise RuntimeError("The controlled export failure was not detected.")


def _source_rows(specs: list) -> list:
    loaded = []
    for spec in specs:
        frame = read_source_csv(SOURCE_DIR / spec["file_name"])
        records = frame.to_dict(orient="records")
        loaded.append((spec, records))
    return loaded


def _person_by_id(person_df: pd.DataFrame) -> dict:
    return {int(row.person_id): row for row in person_df.itertuples(index=False)}


def _death_by_id(death_df: pd.DataFrame) -> dict:
    grouped = {}
    for row in death_df.itertuples(index=False):
        grouped.setdefault(int(row.person_id), []).append(row)
    return grouped


def validate(person_df: pd.DataFrame, death_df: pd.DataFrame) -> list:
    results = []
    _check_shape(results, person_df, death_df)
    _check_required_fields(results, person_df, death_df)
    _check_relationships(results, person_df, death_df)
    _check_dates(results, person_df, death_df)
    _check_concepts(results, person_df, death_df)
    deaths_by_hospital = _check_source_agreement(results, person_df, death_df)
    _check_expected_counts(results, person_df, death_df, deaths_by_hospital)
    return results


def _check_shape(results: list, person_df: pd.DataFrame, death_df: pd.DataFrame) -> None:
    check(
        results,
        "PERSON columns follow OMOP CDM v5.4",
        list(person_df.columns) == PERSON_COLUMNS,
        ", ".join(person_df.columns),
    )
    check(
        results,
        "DEATH columns follow OMOP CDM v5.4",
        list(death_df.columns) == DEATH_COLUMNS,
        ", ".join(death_df.columns),
    )
    null_ids = int(person_df["person_id"].isna().sum())
    duplicate_ids = int(person_df["person_id"].duplicated().sum())
    check(
        results,
        "person_id is unique and not null",
        null_ids == 0 and duplicate_ids == 0,
        f"null={null_ids}, duplicates={duplicate_ids}",
    )


def _check_required_fields(results: list, person_df: pd.DataFrame, death_df: pd.DataFrame) -> None:
    for column in PERSON_REQUIRED:
        nulls = int(person_df[column].isna().sum())
        check(results, f"PERSON.{column} has no nulls", nulls == 0, f"null={nulls}")
    for column in DEATH_REQUIRED:
        nulls = int(death_df[column].isna().sum())
        check(results, f"DEATH.{column} has no nulls", nulls == 0, f"null={nulls}")


def _check_relationships(results: list, person_df: pd.DataFrame, death_df: pd.DataFrame) -> None:
    person_ids = set(person_df["person_id"].dropna().astype(int))
    death_ids = death_df["person_id"].dropna().astype(int)
    missing = sorted(set(death_ids) - person_ids)
    check(
        results,
        "Every DEATH person_id exists in PERSON",
        not missing,
        "ok" if not missing else f"missing person_id values: {missing[:8]}",
    )
    duplicate_deaths = int(death_ids.duplicated().sum())
    check(
        results,
        "At most one DEATH row per person",
        duplicate_deaths == 0,
        f"duplicate person_id values={duplicate_deaths}",
    )


def _check_dates(results: list, person_df: pd.DataFrame, death_df: pd.DataFrame) -> None:
    birth_problems = []
    for row in person_df.itertuples(index=False):
        if pd.isna(row.birth_datetime):
            birth_problems.append(f"person_id {row.person_id} has no birth_datetime")
            continue
        try:
            birth = datetime.strptime(str(row.birth_datetime), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            birth_problems.append(f"person_id {row.person_id} birth_datetime {row.birth_datetime!r}")
            continue
        if (birth.year, birth.month, birth.day) != (
            int(row.year_of_birth),
            int(row.month_of_birth),
            int(row.day_of_birth),
        ):
            birth_problems.append(f"person_id {row.person_id} birth components do not match birth_datetime")
        if (birth.hour, birth.minute, birth.second) != (0, 0, 0):
            birth_problems.append(f"person_id {row.person_id} birth time is not 00:00:00")
    check(
        results,
        "Birth date components match birth_datetime at 00:00:00",
        not birth_problems,
        "ok" if not birth_problems else "; ".join(birth_problems[:5]),
    )

    death_date_problems = []
    for row in death_df.itertuples(index=False):
        try:
            datetime.strptime(str(row.death_date), "%Y-%m-%d")
        except ValueError:
            death_date_problems.append(f"person_id {row.person_id} death_date {row.death_date!r}")
        if not pd.isna(row.death_datetime):
            try:
                death_datetime = datetime.strptime(str(row.death_datetime), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                death_date_problems.append(
                    f"person_id {row.person_id} death_datetime {row.death_datetime!r}"
                )
                continue
            if death_datetime.strftime("%Y-%m-%d") != str(row.death_date):
                death_date_problems.append(
                    f"person_id {row.person_id} death_datetime date differs from death_date"
                )
    check(
        results,
        "Death dates are valid and agree with death_datetime",
        not death_date_problems,
        "ok" if not death_date_problems else "; ".join(death_date_problems[:5]),
    )

    person_birth = person_df.set_index(person_df["person_id"].astype(int))
    order_problems = []
    for row in death_df.itertuples(index=False):
        person_id = int(row.person_id)
        if person_id not in person_birth.index:
            continue
        birth_value = person_birth.at[person_id, "birth_datetime"]
        if pd.isna(birth_value) or pd.isna(row.death_date):
            order_problems.append(f"person_id {person_id} is missing a date")
            continue
        birth = datetime.strptime(str(birth_value), "%Y-%m-%d %H:%M:%S")
        death = datetime.strptime(str(row.death_date), "%Y-%m-%d")
        if death <= birth:
            order_problems.append(f"person_id {person_id} death_date is not after birth")
    check(
        results,
        "Every death_date is after the person's birth date",
        not order_problems,
        "ok" if not order_problems else "; ".join(order_problems[:5]),
    )


def _check_concepts(results: list, person_df: pd.DataFrame, death_df: pd.DataFrame) -> None:
    invented = []
    for column in PERSON_CONCEPT_ZERO:
        values = set(person_df[column].dropna().astype(int))
        if values != {0}:
            invented.append(f"PERSON.{column}={sorted(values)}")
    source_gender = set(person_df["gender_source_concept_id"].dropna().astype(int))
    if not source_gender <= {0}:
        invented.append(f"PERSON.gender_source_concept_id={sorted(source_gender)}")
    for column in PERSON_CONCEPT_NULL:
        if int(person_df[column].notna().sum()) != 0:
            invented.append(f"PERSON.{column} is not null")
    for column in DEATH_CONCEPT_NULL:
        if int(death_df[column].notna().sum()) != 0:
            invented.append(f"DEATH.{column} is not null")
    if int(death_df["cause_source_value"].notna().sum()) != 0:
        invented.append("DEATH.cause_source_value is not null")
    check(
        results,
        "No invented concept IDs",
        not invented,
        "only documented 0 or null values" if not invented else "; ".join(invented),
    )

    gender_mismatch = []
    for row in person_df.itertuples(index=False):
        has_code = not pd.isna(row.gender_source_value)
        has_concept = not pd.isna(row.gender_source_concept_id)
        if has_code != has_concept or (has_concept and int(row.gender_source_concept_id) != 0):
            gender_mismatch.append(int(row.person_id))
    check(
        results,
        "gender_source_concept_id is 0 only when a local sex code exists",
        not gender_mismatch,
        "ok" if not gender_mismatch else f"person_id values: {gender_mismatch[:8]}",
    )
    for column in ["location_id", "provider_id", "care_site_id"]:
        nulls = int(person_df[column].isna().sum())
        check(
            results,
            f"PERSON.{column} is null",
            nulls == len(person_df),
            f"null={nulls} of {len(person_df)}",
        )


def _check_source_agreement(results: list, person_df: pd.DataFrame, death_df: pd.DataFrame) -> dict:
    people = _person_by_id(person_df)
    deaths = _death_by_id(death_df)
    id_problems = []
    sex_problems = []
    death_problems = []
    source_ids = set()
    valid_death_ids = set()
    deaths_by_hospital = {spec["hospital"]: 0 for spec in DEATH_SOURCES}

    for spec, records in _source_rows(PERSON_SOURCES):
        for row_number, record in enumerate(records, start=2):
            context = f"{spec['hospital']} row {row_number}"
            raw_id = record[spec["id_field"]]
            person_id = parse_person_id(raw_id, context)
            source_ids.add(person_id)
            row = people.get(person_id)
            if row is None:
                id_problems.append(f"{context}: person_id {person_id} was lost")
                continue
            if str(row.person_source_value) != str(raw_id).strip() or int(row.person_id) != person_id:
                id_problems.append(f"{context}: identifier was not preserved")

            birth = parse_iso_date(record[spec["birth_field"]], context)
            if birth is None:
                if not pd.isna(row.birth_datetime):
                    id_problems.append(f"{context}: birth date was invented")
            else:
                birth_text = str(record[spec["birth_field"]]).strip()
                expected_datetime = f"{birth_text} 00:00:00"
                if (
                    int(row.year_of_birth) != birth.year
                    or int(row.month_of_birth) != birth.month
                    or int(row.day_of_birth) != birth.day
                    or str(row.birth_datetime) != expected_datetime
                ):
                    id_problems.append(f"{context}: birth date was not preserved")

            sex_field = spec["sex_field"]
            if sex_field and not is_missing(record[sex_field]):
                if str(row.gender_source_value) != str(record[sex_field]).strip():
                    sex_problems.append(f"{context}: Sexo was not preserved")
            elif not pd.isna(row.gender_source_value):
                sex_problems.append(f"{context}: gender_source_value was invented")

    for spec, records in _source_rows(DEATH_SOURCES):
        for row_number, record in enumerate(records, start=2):
            context = f"{spec['hospital']} row {row_number}"
            person_id = parse_person_id(record[spec["id_field"]], context)
            raw_death = record[spec["death_field"]]
            death_rows = deaths.get(person_id, [])
            if is_missing(raw_death):
                if death_rows:
                    death_problems.append(f"{context}: a DEATH row was created without a death date")
                continue
            death = parse_iso_date(raw_death, context)
            if death is None:
                continue
            valid_death_ids.add(person_id)
            deaths_by_hospital[spec["hospital"]] += 1
            if len(death_rows) != 1:
                death_problems.append(f"{context}: expected one DEATH row, found {len(death_rows)}")
                continue
            death_row = death_rows[0]
            death_text = str(raw_death).strip()
            if str(death_row.death_date) != death_text:
                death_problems.append(f"{context}: death_date was changed")
            time_field = spec["time_field"]
            if time_field is None or is_missing(record[time_field]):
                if not pd.isna(death_row.death_datetime):
                    death_problems.append(f"{context}: death_datetime was invented")
            else:
                expected = f"{death_text} {str(record[time_field]).strip()}"
                if str(death_row.death_datetime) != expected:
                    death_problems.append(f"{context}: original death time was not preserved")

    output_ids = set(people)
    extra_ids = sorted(output_ids - source_ids)
    if extra_ids:
        id_problems.append(f"unexpected person_id values: {extra_ids[:8]}")
    extra_deaths = sorted(set(deaths) - valid_death_ids)
    if extra_deaths:
        death_problems.append(f"unexpected DEATH person_id values: {extra_deaths[:8]}")

    check(
        results,
        "Original person identifiers are preserved and no person is lost",
        not id_problems and output_ids == source_ids,
        "ok" if not id_problems and output_ids == source_ids else "; ".join(id_problems[:5]),
    )
    check(
        results,
        "Hospital 1 sex codes are preserved and no sex is invented",
        not sex_problems,
        "ok" if not sex_problems else "; ".join(sex_problems[:5]),
    )
    check(
        results,
        "DEATH rows match valid source dates and original times only",
        not death_problems and set(deaths) == valid_death_ids,
        "ok" if not death_problems and set(deaths) == valid_death_ids else "; ".join(death_problems[:5]),
    )
    return deaths_by_hospital


def _check_expected_counts(
    results: list,
    person_df: pd.DataFrame,
    death_df: pd.DataFrame,
    deaths_by_hospital: dict,
) -> None:
    with_time = int(death_df["death_datetime"].notna().sum())
    without_time = int(death_df["death_datetime"].isna().sum())
    check(
        results,
        "Current dataset has 300 PERSON rows",
        len(person_df) == EXPECTED_PERSON_ROWS,
        f"found {len(person_df)}",
        blocking=False,
    )
    check(
        results,
        "Current dataset has 40 DEATH rows",
        len(death_df) == EXPECTED_DEATH_ROWS,
        f"found {len(death_df)}",
        blocking=False,
    )
    for hospital, expected in EXPECTED_DEATHS_BY_HOSPITAL.items():
        found = deaths_by_hospital[hospital]
        check(
            results,
            f"Current dataset has {expected} deaths for {hospital}",
            found == expected,
            f"found {found}",
            blocking=False,
        )
    check(
        results,
        "Current dataset has 14 death_datetime values and 26 nulls",
        with_time == EXPECTED_DEATH_DATETIME_ROWS and without_time == EXPECTED_NULL_DEATH_DATETIME_ROWS,
        f"with death_datetime={with_time}, without death_datetime={without_time}",
        blocking=False,
    )


def validate_exports(paths: list) -> list:
    results = []
    for path in paths:
        bad_cells = []
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            for column, value in record.items():
                if value in BANNED_NULL_TOKENS:
                    bad_cells.append(f"row {row_number} {column}={value!r}")
        check(
            results,
            f"{path.name} exports nulls as empty fields",
            not bad_cells,
            "ok" if not bad_cells else "; ".join(bad_cells[:5]),
        )
    return results


def _check_visit_reference(results: list, visit_df: pd.DataFrame, issues_df: pd.DataFrame, visits_by_hospital: dict) -> None:
    """Expected counts are regression tests for this dataset. They do not create or remove rows."""
    check(
        results,
        "Current dataset has 1825 VISIT_OCCURRENCE rows",
        len(visit_df) == EXPECTED_VISIT_ROWS,
        f"found {len(visit_df)}",
        blocking=False,
    )
    for hospital, expected in EXPECTED_VISITS_BY_HOSPITAL.items():
        found = visits_by_hospital.get(hospital, 0)
        check(
            results,
            f"Current dataset has {expected} visits for {hospital}",
            found == expected,
            f"found {found}",
            blocking=False,
        )

    episode_id = EXPECTED_LONG_EPISODE["visit_occurrence_id"]
    match = visit_df.loc[visit_df["visit_occurrence_id"] == episode_id]
    if len(match) != 1:
        check(
            results,
            "Episode 1006738901 keeps its observed 598-day interval",
            False,
            f"found {len(match)} rows",
            blocking=False,
        )
    else:
        row = match.iloc[0]
        start = datetime.strptime(str(row.visit_start_date), "%Y-%m-%d")
        end = datetime.strptime(str(row.visit_end_date), "%Y-%m-%d")
        kept = (
            str(row.visit_start_date) == EXPECTED_LONG_EPISODE["visit_start_date"]
            and str(row.visit_end_date) == EXPECTED_LONG_EPISODE["visit_end_date"]
            and (end - start).days == EXPECTED_LONG_EPISODE["span_days"]
        )
        check(
            results,
            "Episode 1006738901 keeps its observed 598-day interval",
            kept,
            f"{row.visit_start_date} to {row.visit_end_date}, {(end - start).days} days",
            blocking=False,
        )

    for issue_type, expected_by_hospital in EXPECTED_WARNINGS_BY_HOSPITAL.items():
        subset = issues_df.loc[issues_df["issue_type"] == issue_type]
        for hospital, expected in expected_by_hospital.items():
            found = int((subset["hospital"] == hospital).sum())
            check(
                results,
                f"Current dataset has {expected} {issue_type} warnings for {hospital}",
                found == expected,
                f"found {found}",
                blocking=False,
            )


def print_report(
    person_df: pd.DataFrame,
    death_df: pd.DataFrame,
    checks: list,
    paths: list,
    visit_df: pd.DataFrame | None = None,
    issues_df: pd.DataFrame | None = None,
    condition_df: pd.DataFrame | None = None,
    condition_stats: dict | None = None,
    measurement_stats: dict | None = None,
    drug_stats: dict | None = None,
) -> None:
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 30)
    if paths:
        print("Files written:")
        for path in paths:
            print(f"  {path.relative_to(PROJECT_ROOT).as_posix()}")
    else:
        print("Output CSV files were not written.")
    print(f"PERSON records: {len(person_df)}")
    print(f"DEATH records: {len(death_df)}")
    print(f"DEATH rows with death_datetime: {int(death_df['death_datetime'].notna().sum())}")
    print(f"DEATH rows without death_datetime: {int(death_df['death_datetime'].isna().sum())}")
    if visit_df is not None:
        print(f"VISIT_OCCURRENCE records: {len(visit_df)}")
    if condition_df is not None and condition_stats is not None:
        print(f"CONDITION_OCCURRENCE records: {condition_stats['condition_rows']}")
        print(f"CONDITION_OCCURRENCE by hospital: {condition_stats['by_hospital']}")
        print(f"Mapped Condition rows: {condition_stats['mapped_rows']}")
        print(f"condition_concept_id 0: {condition_stats['concept_zero_rows']}")
        print(f"Original rows represented: {condition_stats['source_rows_represented']}")
        print(f"Original rows outside CONDITION_OCCURRENCE: {condition_stats['source_rows_outside']}")
        print(
            f"diagnosis_lineage.csv physical rows: {condition_stats['lineage_rows']}; "
            f"distinct source records: {condition_stats['lineage_source_records']}"
        )
        print(f"Partially resolved diagnosis codes: {condition_stats['partial_codes'] or 'none'}")
    if measurement_stats is not None:
        print(f"MEASUREMENT records: {measurement_stats['rows']}")
        print(f"MEASUREMENT by hospital: {measurement_stats['by_hospital']}")
        print(f"Standard measurement concepts by hospital: {measurement_stats['mapped_by_hospital']}")
        print(f"Unmapped measurements by hospital: {measurement_stats['unmapped_by_hospital']}")
        print(f"Hospital 1 mapped codes: {measurement_stats['manual_codes']}")
        print(f"Equivalent mapping rows: {measurement_stats['equivalent_rows']}")
        print(f"Broader mapping rows: {measurement_stats['broader_rows']}")
        print(f"Missing units: {measurement_stats['missing_units']}")
        print(f"Unmapped units: {measurement_stats['unmapped_units']}")
        print(f"Populated reference ranges: {measurement_stats['ranges']}")
        print(f"Measurements after recorded death: {measurement_stats['after_death']}")
        print(
            "Coverage: official LOINC "
            f"{measurement_stats['mapped_by_hospital'].get('Hospital 2', 0)}/{measurement_stats['rows']}; "
            "final implemented "
            f"{measurement_stats['mapped_rows']}/{measurement_stats['rows']}; "
            "Hospital 3 standard concepts 0."
        )
    if drug_stats is not None:
        print(f"DRUG_EXPOSURE records: {drug_stats['rows']}")
        print(f"Original medication rows: {drug_stats['source_rows']}")
        print(f"DRUG_EXPOSURE by hospital: {drug_stats['by_hospital']}")
        print(f"Standard drug concepts by hospital: {drug_stats['mapped_by_hospital']}")
        print(f"Unmapped drug rows by hospital: {drug_stats['unmapped_by_hospital']}")
        print(f"Mapped drug rows: {drug_stats['mapped_rows']}")
        print(f"Unmapped drug rows: {drug_stats['unmapped_rows']}")
        print(f"Confirmed combination source rows: {drug_stats['combination_source_rows']}")
        print(f"Extra exposure rows from combinations: {drug_stats['extra_rows']}")
        print(f"Ambiguous drug mappings: {drug_stats['ambiguous_rows']}")
        print(
            "Route rows: standard "
            f"{drug_stats['route_standard_rows']}, unmapped {drug_stats['route_unmapped_rows']}, "
            f"missing {drug_stats['route_missing_rows']}"
        )
        print(f"Rows with sig text: {drug_stats['sig_rows']}")
        print(f"Prescription ends after the derived visit: {drug_stats['end_after_visit']}")
        print(f"Prescription ends after death: {drug_stats['end_after_death']}")
    if issues_df is not None:
        print(f"Data-quality warnings: {len(issues_df)}")
        if len(issues_df):
            counts = issues_df.groupby(["issue_type", "hospital"]).size()
            for (issue_type, hospital), count in counts.items():
                print(f"  {issue_type} / {hospital}: {int(count)}")
    print("Validation:")
    blocking_failed = 0
    regression_failed = 0
    for item in checks:
        blocking = item.get("blocking", True)
        if item["passed"]:
            status = "PASS"
        elif blocking:
            status = "FAIL"
            blocking_failed += 1
        else:
            status = "REGRESSION"
            regression_failed += 1
        print(f"  [{status}] {item['name']}: {item['detail']}")
    if blocking_failed:
        print(f"Structural validation failures: {blocking_failed}. No source value was imputed to force a check to pass.")
    if regression_failed:
        print(
            f"Regression differences: {regression_failed}. "
            "These compare the current dataset with recorded counts. They are not CDM integrity errors and do not block export."
        )
    if not blocking_failed and not regression_failed:
        print("All validations passed.")
    print("PERSON, first 5 rows:")
    print(person_df.head(5).to_string(index=False))
    print("DEATH, first 5 rows:")
    print(death_df.head(5).to_string(index=False))
    if visit_df is not None:
        print("VISIT_OCCURRENCE, first 5 rows:")
        print(visit_df.head(5).to_string(index=False))


def main() -> int:
    try:
        self_check_publish()
        person_df = build_person()
        death_df = build_death()
        visit_df, events, account = build_visit_occurrence()
        visit_issues = collect_visit_issues(events, load_death_index(), undated_events=account["undated"])
        visit_checks, visits_by_hospital = validate_visit_occurrence(visit_df, person_df, events)
        condition_df, lineage_df, condition_issue_rows, condition_stats, store = build_condition_occurrence()
        measurement_df, measurement_lineage_df, measurement_issue_rows, measurement_stats = build_measurement(store)
        drug_df, drug_lineage_df, drug_issue_rows, drug_stats = build_drug_exposure(person_df, visit_df, store)
    except (ValueError, RuntimeError) as exc:
        print("ETL stopped. A source value could not be transformed without inventing data.")
        print(exc)
        return 1

    type_rank = {name: index for index, name in enumerate(ISSUE_TYPE_ORDER)}
    condition_issue_rows.sort(
        key=lambda item: (
            type_rank[item["issue_type"]],
            item["hospital"],
            item["visit_occurrence_id"],
            item["source_row"],
        )
    )
    drug_issue_rows.sort(
        key=lambda item: (
            type_rank[item["issue_type"]],
            item["hospital"],
            item["visit_occurrence_id"],
            item["source_row"],
        )
    )
    issues_df = pd.concat(
        [
            visit_issues,
            issue_frame(condition_issue_rows),
            issue_frame(measurement_issue_rows),
            issue_frame(drug_issue_rows),
        ],
        ignore_index=True,
    )
    checks = validate(person_df, death_df)
    checks.extend(visit_checks)
    _check_visit_reference(checks, visit_df, issues_df, visits_by_hospital)
    validate_condition_occurrence(condition_df, lineage_df, person_df, visit_df, store, condition_stats, check_with(checks))
    validate_measurement(measurement_df, measurement_lineage_df, person_df, visit_df, store, measurement_stats, check_with(checks))
    validate_drug_exposure(drug_df, drug_lineage_df, person_df, visit_df, store, drug_stats, check_with(checks))
    vocabulary_sha = sha256_file(find_vocabulary_zip())
    check(
        checks,
        "Athena package SHA-256 matches the documented package",
        vocabulary_sha == DOCUMENTED_VOCABULARY_SHA256,
        vocabulary_sha,
    )
    blocking_failed = [item for item in checks if item.get("blocking", True) and not item["passed"]]
    if blocking_failed:
        print("ETL stopped before export because a structural validation failed. Output CSV files were not written or overwritten.")
        print_report(person_df, death_df, checks, [], visit_df, issues_df, condition_df, condition_stats, measurement_stats, drug_stats)
        return 1

    frames = [
        (person_df, OUTPUT_DIR / "PERSON.csv"),
        (death_df, OUTPUT_DIR / "DEATH.csv"),
        (visit_df, OUTPUT_DIR / "VISIT_OCCURRENCE.csv"),
        (condition_df, OUTPUT_DIR / "CONDITION_OCCURRENCE.csv"),
        (lineage_df, OUTPUT_DIR / "diagnosis_lineage.csv"),
        (measurement_df, OUTPUT_DIR / "MEASUREMENT.csv"),
        (measurement_lineage_df, OUTPUT_DIR / "measurement_lineage.csv"),
        (drug_df, OUTPUT_DIR / "DRUG_EXPOSURE.csv"),
        (drug_lineage_df, OUTPUT_DIR / "drug_lineage.csv"),
        (issues_df, OUTPUT_DIR / "data_quality_issues.csv"),
    ]
    export_checks = publish_tables(frames)
    checks.extend(export_checks)
    published = [path for _frame, path in frames] if all(item["passed"] or not item.get("blocking", True) for item in export_checks) else []
    if not published:
        print("ETL stopped before replacing outputs because an export check failed. Existing files were left unchanged.")
    print_report(person_df, death_df, checks, published, visit_df, issues_df, condition_df, condition_stats, measurement_stats, drug_stats)
    structural_ok = all(item["passed"] or not item.get("blocking", True) for item in checks)
    if structural_ok and published:
        write_execution_manifest(checks, published)
    return 0 if structural_ok else 1


def write_execution_manifest(checks: list, published: list[Path]) -> None:
    """Record hashes, counts, and validation results for this ETL run."""
    import numpy

    lines = [
        "# Execution manifest",
        "",
        f"Execution date: {datetime.now().isoformat(timespec='seconds')}",
        f"Python: {sys.version.split()[0]}",
        f"pandas: {pd.__version__}",
        f"numpy: {numpy.__version__}",
        "",
    ]

    def add_hashes(title: str, paths: list[Path]) -> None:
        lines.append(f"## {title}")
        for path in paths:
            lines.append(f"- `{path.name}`: {sha256_file(path)}")
        lines.append("")

    add_hashes("Source files", sorted(SOURCE_DIR.glob("*.csv")))
    add_hashes("Vocabulary package", [find_vocabulary_zip()])
    add_hashes("Mapping dictionaries", sorted((PROJECT_ROOT / "documentation" / "mappings").glob("*.csv")))
    add_hashes("Output files", published)
    lines.append("## Row counts")
    for path in published:
        with path.open(encoding="utf-8") as handle:
            count = sum(1 for _ in handle) - 1
        lines.append(f"- `{path.name}`: {count}")
    lines.append("")
    lines.append("## Validation")
    for item in checks:
        state = "passed" if item["passed"] else "failed"
        kind = "blocking" if item.get("blocking", True) else "regression"
        lines.append(f"- {state} ({kind}): {item['name']}")
    lines.append("")
    destination = PROJECT_ROOT / "documentation" / "execution_manifest.md"
    destination.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {destination}")


def check_with(results: list):
    """Adapt the shared check() function to the condition validator."""
    def _record(name: str, passed: bool, detail: str, blocking: bool = True) -> None:
        check(results, name, passed, detail, blocking=blocking)
    return _record


if __name__ == "__main__":
    sys.exit(main())
