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
