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
