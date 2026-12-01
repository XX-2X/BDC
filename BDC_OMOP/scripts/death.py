"""Build the OMOP CDM v5.4 DEATH table from the three hospital patient files.

Transformations follow documentation/STTM.xlsx, sheet DEATH.
estadoVital is not read and is not mapped.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from person import (
    SOURCE_DIR,
    is_missing,
    load_source_rows,
    parse_iso_date,
    parse_person_id,
    read_source_csv,
    register_person_id,
)

DEATH_COLUMNS = [
    "person_id",
    "death_date",
    "death_datetime",
    "death_type_concept_id",
    "cause_concept_id",
    "cause_source_value",
    "cause_source_concept_id",
]

DEATH_SOURCES = [
    {
        "hospital": "Hospital 1",
        "file_name": "paciente_hospital1.csv",
        "id_field": "NHC",
        "death_field": "fechaExitus",
        "time_field": "HoraExitus",
    },
    {
        "hospital": "Hospital 2",
        "file_name": "paciente_hospital2.csv",
        "id_field": "paciente_id",
        "death_field": "fecha_muerte",
        "time_field": None,
    },
    {
        "hospital": "Hospital 3",
        "file_name": "paciente_hospital3.csv",
        "id_field": "id_px",
        "death_field": "fecha_death",
        "time_field": None,
    },
]

# Required and expected values from the STTM
DEATH_REQUIRED = ["person_id", "death_date"]
DEATH_CONCEPT_NULL = [
    "death_type_concept_id",
    "cause_concept_id",
    "cause_source_concept_id",
]
EXPECTED_DEATH_ROWS = 40
EXPECTED_DEATHS_BY_HOSPITAL = {"Hospital 1": 14, "Hospital 2": 11, "Hospital 3": 15}
EXPECTED_DEATH_DATETIME_ROWS = 14
EXPECTED_NULL_DEATH_DATETIME_ROWS = 26


def parse_clock_time(raw_value, context: str):
    """Return the original HH:MM:SS text, or None when the time is absent."""
    if is_missing(raw_value):
        return None
    text = str(raw_value).strip()
    try:
        datetime.strptime(text, "%H:%M:%S")
    except ValueError as exc:
        raise ValueError(
            f"{context}: {text!r} is not a valid HH:MM:SS time. The value was not replaced."
        ) from exc
    return text


def build_death(source_dir: Path | None = None) -> pd.DataFrame:
    """Return one DEATH row for each patient with a valid death date."""
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    rows = []
    seen_ids = {}

    for spec in DEATH_SOURCES:
        file_name = spec["file_name"]
        frame = read_source_csv(source_dir / file_name)
        required = [spec["id_field"], spec["death_field"]]
        if spec["time_field"]:
            required.append(spec["time_field"])
        missing = [column for column in required if column not in frame.columns]
        if missing:
            raise ValueError(f"{file_name} is missing required columns: {', '.join(missing)}")

        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({file_name}, row {row_number})"
            person_id = parse_person_id(record[spec["id_field"]], context)
            register_person_id(seen_ids, person_id, spec["hospital"], file_name, row_number)

            death = parse_iso_date(record[spec["death_field"]], f"{context}, {spec['death_field']}")
            if death is None:
                continue

            death_text = str(record[spec["death_field"]]).strip()
            death_datetime = pd.NA
            time_field = spec["time_field"]
            if time_field:
                clock_time = parse_clock_time(record[time_field], f"{context}, {time_field}")
                if clock_time is not None:
                    death_datetime = f"{death_text} {clock_time}"

            rows.append(
                {
                    "person_id": person_id,
                    "death_date": death_text,
                    "death_datetime": death_datetime,
                    "death_type_concept_id": pd.NA,
                    "cause_concept_id": pd.NA,
                    "cause_source_value": pd.NA,
                    "cause_source_concept_id": pd.NA,
                }
            )

    death = pd.DataFrame(rows, columns=DEATH_COLUMNS)
    for column in ["person_id", "death_type_concept_id", "cause_concept_id", "cause_source_concept_id"]:
        death[column] = death[column].astype("Int64")
    for column in ["death_date", "death_datetime", "cause_source_value"]:
        death[column] = death[column].astype("string")
    return death


def _check(results: list, name: str, passed: bool, detail: str, blocking: bool = True) -> None:
    """Store one validation result."""
    results.append(
        {"name": name, "passed": bool(passed), "detail": detail, "blocking": blocking}
    )


def validate_death(
    death_df: pd.DataFrame,
    person_df: pd.DataFrame,
    source_dir: Path | None = None,
) -> list:
    """Check DEATH shape, links to PERSON, dates, concepts, and source agreement."""
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    results = []
    deaths = {}
    for row in death_df.itertuples(index=False):
        deaths.setdefault(int(row.person_id), []).append(row)

    # Columns, required fields, and uniqueness
    _check(
        results,
        "DEATH columns follow OMOP CDM v5.4",
        list(death_df.columns) == DEATH_COLUMNS,
        ", ".join(death_df.columns),
    )
    for column in DEATH_REQUIRED:
        nulls = int(death_df[column].isna().sum())
        _check(results, f"DEATH.{column} has no nulls", nulls == 0, f"null={nulls}")

    person_ids = set(person_df["person_id"].dropna().astype(int))
    death_ids = death_df["person_id"].dropna().astype(int)
    missing = sorted(set(death_ids) - person_ids)
    _check(
        results,
        "Every DEATH person_id exists in PERSON",
        not missing,
        "ok" if not missing else f"missing person_id values: {missing[:8]}",
    )
    duplicate_deaths = int(death_ids.duplicated().sum())
    _check(
        results,
        "At most one DEATH row per person",
        duplicate_deaths == 0,
        f"duplicate person_id values={duplicate_deaths}",
    )

    # Death dates and agreement with death_datetime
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
    _check(
        results,
        "Death dates are valid and agree with death_datetime",
        not death_date_problems,
        "ok" if not death_date_problems else "; ".join(death_date_problems[:5]),
    )

    # Death must be after birth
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
    _check(
        results,
        "Every death_date is after the person's birth date",
        not order_problems,
        "ok" if not order_problems else "; ".join(order_problems[:5]),
    )

    # Only documented null concept fields
    invented = []
    for column in DEATH_CONCEPT_NULL:
        if int(death_df[column].notna().sum()) != 0:
            invented.append(f"DEATH.{column} is not null")
    if int(death_df["cause_source_value"].notna().sum()) != 0:
        invented.append("DEATH.cause_source_value is not null")
    _check(
        results,
        "No invented DEATH concept IDs",
        not invented,
        "only documented null values" if not invented else "; ".join(invented),
    )

    # Compare DEATH with the original patient files
    death_problems = []
    valid_death_ids = set()
    deaths_by_hospital = {spec["hospital"]: 0 for spec in DEATH_SOURCES}
    for spec, records in load_source_rows(DEATH_SOURCES, source_dir):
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

    extra_deaths = sorted(set(deaths) - valid_death_ids)
    if extra_deaths:
        death_problems.append(f"unexpected DEATH person_id values: {extra_deaths[:8]}")
    _check(
        results,
        "DEATH rows match valid source dates and original times only",
        not death_problems and set(deaths) == valid_death_ids,
        "ok" if not death_problems and set(deaths) == valid_death_ids else "; ".join(death_problems[:5]),
    )

    # Dataset size for this assignment (does not create rows)
    with_time = int(death_df["death_datetime"].notna().sum())
    without_time = int(death_df["death_datetime"].isna().sum())
    _check(
        results,
        "Current dataset has 40 DEATH rows",
        len(death_df) == EXPECTED_DEATH_ROWS,
        f"found {len(death_df)}",
        blocking=False,
    )
    for hospital, expected in EXPECTED_DEATHS_BY_HOSPITAL.items():
        found = deaths_by_hospital[hospital]
        _check(
            results,
            f"Current dataset has {expected} deaths for {hospital}",
            found == expected,
            f"found {found}",
            blocking=False,
        )
    _check(
        results,
        "Current dataset has 14 death_datetime values and 26 nulls",
        with_time == EXPECTED_DEATH_DATETIME_ROWS and without_time == EXPECTED_NULL_DEATH_DATETIME_ROWS,
        f"with death_datetime={with_time}, without death_datetime={without_time}",
        blocking=False,
    )
    return results
