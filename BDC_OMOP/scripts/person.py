"""Build the OMOP CDM v5.4 PERSON table from the three hospital patient files.

Transformations follow documentation/STTM.xlsx, sheet PERSON.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = PROJECT_ROOT / "data" / "source"

PERSON_COLUMNS = [
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "birth_datetime",
    "race_concept_id",
    "ethnicity_concept_id",
    "location_id",
    "provider_id",
    "care_site_id",
    "person_source_value",
    "gender_source_value",
    "gender_source_concept_id",
    "race_source_value",
    "race_source_concept_id",
    "ethnicity_source_value",
    "ethnicity_source_concept_id",
]

PERSON_SOURCES = [
    {
        "hospital": "Hospital 1",
        "file_name": "paciente_hospital1.csv",
        "id_field": "NHC",
        "birth_field": "FecNaci",
        "sex_field": "Sexo",
    },
    {
        "hospital": "Hospital 2",
        "file_name": "paciente_hospital2.csv",
        "id_field": "paciente_id",
        "birth_field": "fecha_nacim",
        "sex_field": None,
    },
    {
        "hospital": "Hospital 3",
        "file_name": "paciente_hospital3.csv",
        "id_field": "id_px",
        "birth_field": "fecha_birth",
        "sex_field": None,
    },
]

INTEGER_COLUMNS = [
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
    "location_id",
    "provider_id",
    "care_site_id",
    "gender_source_concept_id",
    "race_source_concept_id",
    "ethnicity_source_concept_id",
]

# Required and expected values from the STTM
PERSON_REQUIRED = [
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
]
PERSON_CONCEPT_ZERO = ["gender_concept_id", "race_concept_id", "ethnicity_concept_id"]
PERSON_CONCEPT_NULL = [
    "race_source_concept_id",
    "ethnicity_source_concept_id",
]
EXPECTED_PERSON_ROWS = 300


def is_missing(value) -> bool:
    """True when a source cell is empty or contains the text NULL."""
    if value is None or pd.isna(value):
        return True
    text = str(value).strip()
    return text == "" or text.upper() == "NULL"


def read_source_csv(path: Path) -> pd.DataFrame:
    """Read a source file as text, without turning the token NULL into a real null."""
    if not path.is_file():
        raise ValueError(f"Source file not found: {path.name}")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def parse_person_id(raw_value, context: str) -> int:
    """Use the original integer identifier. Do not generate a surrogate key."""
    if is_missing(raw_value):
        raise ValueError(f"{context}: identifier is missing. No surrogate key was generated.")
    text = str(raw_value).strip()
    if not text.isdigit():
        raise ValueError(
            f"{context}: identifier {text!r} is not an integer. No surrogate key was generated."
        )
    return int(text)


def register_person_id(seen: dict, person_id: int, hospital: str, file_name: str, row_number: int) -> None:
    """Reject duplicated identifiers instead of replacing them."""
    if person_id in seen:
        previous = seen[person_id]
        raise ValueError(
            f"person_id {person_id} is not globally unique. "
            f"It appears in {previous[0]} ({previous[1]}, row {previous[2]}) and "
            f"{hospital} ({file_name}, row {row_number}). No surrogate key was generated."
        )
    seen[person_id] = (hospital, file_name, row_number)


def parse_iso_date(raw_value, context: str):
    """Return a date, or None when the source value is absent."""
    if is_missing(raw_value):
        return None
    text = str(raw_value).strip()
    try:
        return datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(
            f"{context}: {text!r} is not a valid YYYY-MM-DD date. The value was not replaced."
        ) from exc


def _require_columns(frame: pd.DataFrame, columns: list, file_name: str) -> None:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"{file_name} is missing required columns: {', '.join(missing)}")


def _empty_person_row(person_id: int, source_value: str) -> dict:
    return {
        "person_id": person_id,
        "gender_concept_id": 0,
        "year_of_birth": pd.NA,
        "month_of_birth": pd.NA,
        "day_of_birth": pd.NA,
        "birth_datetime": pd.NA,
        "race_concept_id": 0,
        "ethnicity_concept_id": 0,
        "location_id": pd.NA,
        "provider_id": pd.NA,
        "care_site_id": pd.NA,
        "person_source_value": source_value,
        "gender_source_value": pd.NA,
        "gender_source_concept_id": pd.NA,
        "race_source_value": pd.NA,
        "race_source_concept_id": pd.NA,
        "ethnicity_source_value": pd.NA,
        "ethnicity_source_concept_id": pd.NA,
    }


def build_person(source_dir: Path | None = None) -> pd.DataFrame:
    """Read the three patient files and return PERSON in CDM v5.4 column order."""
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    rows = []
    seen_ids = {}

    for spec in PERSON_SOURCES:
        file_name = spec["file_name"]
        frame = read_source_csv(source_dir / file_name)
        required = [spec["id_field"], spec["birth_field"]]
        if spec["sex_field"]:
            required.append(spec["sex_field"])
        _require_columns(frame, required, file_name)

        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({file_name}, row {row_number})"
            raw_id = record[spec["id_field"]]
            person_id = parse_person_id(raw_id, context)
            register_person_id(seen_ids, person_id, spec["hospital"], file_name, row_number)

            row = _empty_person_row(person_id, str(raw_id).strip())
            birth = parse_iso_date(record[spec["birth_field"]], f"{context}, {spec['birth_field']}")
            if birth is not None:
                birth_text = str(record[spec["birth_field"]]).strip()
                row["year_of_birth"] = birth.year
                row["month_of_birth"] = birth.month
                row["day_of_birth"] = birth.day
                row["birth_datetime"] = f"{birth_text} 00:00:00"

            sex_field = spec["sex_field"]
            if sex_field and not is_missing(record[sex_field]):
                row["gender_source_value"] = str(record[sex_field]).strip()
                row["gender_source_concept_id"] = 0

            rows.append(row)

    person = pd.DataFrame(rows, columns=PERSON_COLUMNS)
    for column in INTEGER_COLUMNS:
        person[column] = person[column].astype("Int64")
    for column in [
        "birth_datetime",
        "person_source_value",
        "gender_source_value",
        "race_source_value",
        "ethnicity_source_value",
    ]:
        person[column] = person[column].astype("string")
    return person


def _check(results: list, name: str, passed: bool, detail: str, blocking: bool = True) -> None:
    """Store one validation result."""
    results.append(
        {"name": name, "passed": bool(passed), "detail": detail, "blocking": blocking}
    )


def load_source_rows(specs: list, source_dir: Path) -> list:
    """Load each source file once and keep the hospital metadata."""
    loaded = []
    for spec in specs:
        frame = read_source_csv(source_dir / spec["file_name"])
        loaded.append((spec, frame.to_dict(orient="records")))
    return loaded


def validate_person(person_df: pd.DataFrame, source_dir: Path | None = None) -> list:
    """Check PERSON shape, required fields, dates, concepts, and source agreement."""
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    results = []
    people = {int(row.person_id): row for row in person_df.itertuples(index=False)}

    # Columns and identifiers
    _check(
        results,
        "PERSON columns follow OMOP CDM v5.4",
        list(person_df.columns) == PERSON_COLUMNS,
        ", ".join(person_df.columns),
    )
    null_ids = int(person_df["person_id"].isna().sum())
    duplicate_ids = int(person_df["person_id"].duplicated().sum())
    _check(
        results,
        "person_id is unique and not null",
        null_ids == 0 and duplicate_ids == 0,
        f"null={null_ids}, duplicates={duplicate_ids}",
    )
    for column in PERSON_REQUIRED:
        nulls = int(person_df[column].isna().sum())
        _check(results, f"PERSON.{column} has no nulls", nulls == 0, f"null={nulls}")

    # Birth dates must match year/month/day at midnight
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
    _check(
        results,
        "Birth date components match birth_datetime at 00:00:00",
        not birth_problems,
        "ok" if not birth_problems else "; ".join(birth_problems[:5]),
    )

    # Only documented concept values (0 or null)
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
    _check(
        results,
        "No invented PERSON concept IDs",
        not invented,
        "only documented 0 or null values" if not invented else "; ".join(invented),
    )

    gender_mismatch = []
    for row in person_df.itertuples(index=False):
        has_code = not pd.isna(row.gender_source_value)
        has_concept = not pd.isna(row.gender_source_concept_id)
        if has_code != has_concept or (has_concept and int(row.gender_source_concept_id) != 0):
            gender_mismatch.append(int(row.person_id))
    _check(
        results,
        "gender_source_concept_id is 0 only when a local sex code exists",
        not gender_mismatch,
        "ok" if not gender_mismatch else f"person_id values: {gender_mismatch[:8]}",
    )
    for column in ["location_id", "provider_id", "care_site_id"]:
        nulls = int(person_df[column].isna().sum())
        _check(
            results,
            f"PERSON.{column} is null",
            nulls == len(person_df),
            f"null={nulls} of {len(person_df)}",
        )

    # Compare PERSON with the original patient files
    id_problems = []
    sex_problems = []
    source_ids = set()
    for spec, records in load_source_rows(PERSON_SOURCES, source_dir):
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

    output_ids = set(people)
    extra_ids = sorted(output_ids - source_ids)
    if extra_ids:
        id_problems.append(f"unexpected person_id values: {extra_ids[:8]}")
    _check(
        results,
        "Original person identifiers are preserved and no person is lost",
        not id_problems and output_ids == source_ids,
        "ok" if not id_problems and output_ids == source_ids else "; ".join(id_problems[:5]),
    )
    _check(
        results,
        "Hospital 1 sex codes are preserved and no sex is invented",
        not sex_problems,
        "ok" if not sex_problems else "; ".join(sex_problems[:5]),
    )

    # Dataset size for this assignment (does not create rows)
    _check(
        results,
        "Current dataset has 300 PERSON rows",
        len(person_df) == EXPECTED_PERSON_ROWS,
        f"found {len(person_df)}",
        blocking=False,
    )
    return results
