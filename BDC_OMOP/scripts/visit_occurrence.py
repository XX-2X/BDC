"""Build the OMOP CDM v5.4 VISIT_OCCURRENCE table from the twelve clinical files.

Transformations follow documentation/STTM.xlsx, sheet VISIT_OCCURRENCE.
Each source episode is one visit. Original episode identifiers are preserved.
Prescription end dates are read only to confirm that they are not used.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from person import SOURCE_DIR, is_missing, parse_person_id, read_source_csv

VISIT_COLUMNS = [
    "visit_occurrence_id",
    "person_id",
    "visit_concept_id",
    "visit_start_date",
    "visit_start_datetime",
    "visit_end_date",
    "visit_end_datetime",
    "visit_type_concept_id",
    "provider_id",
    "care_site_id",
    "visit_source_value",
    "visit_source_concept_id",
    "admitted_from_concept_id",
    "admitted_from_source_value",
    "discharged_to_concept_id",
    "discharged_to_source_value",
    "preceding_visit_occurrence_id",
]

VISIT_REQUIRED = [
    "visit_occurrence_id",
    "person_id",
    "visit_concept_id",
    "visit_start_date",
    "visit_end_date",
    "visit_type_concept_id",
]

VISIT_NULL_COLUMNS = [
    "visit_start_datetime",
    "visit_end_datetime",
    "provider_id",
    "care_site_id",
    "visit_source_value",
    "visit_source_concept_id",
    "admitted_from_concept_id",
    "admitted_from_source_value",
    "discharged_to_concept_id",
    "discharged_to_source_value",
    "preceding_visit_occurrence_id",
]

# Included events define the visit dates. Prescription end fields are excluded.
INCLUDED_EVENTS = [
    {"hospital": "Hospital 1", "file_name": "diagnosticos_hospital1.csv", "person_field": "NHC", "episode_field": "idEpisodi", "date_field": "FechaDiag", "time_field": "HoraDiag", "datetime_field": None},
    {"hospital": "Hospital 1", "file_name": "laboratorio_hospital1.csv", "person_field": "NHC", "episode_field": "Episodio", "date_field": "FechaExtraccion", "time_field": "HoraExtraccion", "datetime_field": None},
    {"hospital": "Hospital 1", "file_name": "farmacos_hospital1.csv", "person_field": "NHC", "episode_field": "idEpisodi", "date_field": "IniDiaPres", "time_field": "IniHourPres", "datetime_field": None},
    {"hospital": "Hospital 1", "file_name": "signos_vitales_hospital1.csv", "person_field": "NHC", "episode_field": "Episodio", "date_field": "fecha_sv", "time_field": "hora_sv", "datetime_field": None},
    {"hospital": "Hospital 2", "file_name": "diagnosticos_hospital2.csv", "person_field": "paciente_id", "episode_field": "episodio_id", "date_field": None, "time_field": None, "datetime_field": "fecha_hora_diagnostico"},
    {"hospital": "Hospital 2", "file_name": "laboratorio_hospital2.csv", "person_field": "paciente_id", "episode_field": "episodio_id", "date_field": None, "time_field": None, "datetime_field": "fecha_hora_extraccion"},
    {"hospital": "Hospital 2", "file_name": "farmacos_hospital2.csv", "person_field": "paciente_id", "episode_field": "episodio_id", "date_field": None, "time_field": None, "datetime_field": "fecha_hora_inicio"},
    {"hospital": "Hospital 2", "file_name": "signos_vitales_hospital2.csv", "person_field": "paciente_id", "episode_field": "episodio_id", "date_field": None, "time_field": None, "datetime_field": "fecha_hora_signo_vital"},
    {"hospital": "Hospital 3", "file_name": "diagnosticos_hospital3.csv", "person_field": "id_px", "episode_field": "id_epi", "date_field": "fecha_dx", "time_field": None, "datetime_field": None},
    {"hospital": "Hospital 3", "file_name": "laboratorio_hospital3.csv", "person_field": "id_px", "episode_field": "id_epi", "date_field": "fecha_lab", "time_field": "hora_lab", "datetime_field": None},
    {"hospital": "Hospital 3", "file_name": "farmacos_hospital3.csv", "person_field": "id_px", "episode_field": "id_epi", "date_field": "fecha_inicio", "time_field": None, "datetime_field": None},
    {"hospital": "Hospital 3", "file_name": "signos_vitales_hospital3.csv", "person_field": "id_px", "episode_field": "id_epi", "date_field": "fechasv", "time_field": "horasv", "datetime_field": None},
]

EXCLUDED_END_DATES = [
    {"hospital": "Hospital 1", "file_name": "farmacos_hospital1.csv", "episode_field": "idEpisodi", "date_field": "FinDiaPres", "time_field": "FinHourPres"},
    {"hospital": "Hospital 2", "file_name": "farmacos_hospital2.csv", "episode_field": "episodio_id", "date_field": None, "datetime_field": "fecha_hora_fin"},
    {"hospital": "Hospital 3", "file_name": "farmacos_hospital3.csv", "episode_field": "id_epi", "date_field": "fecha_fin", "time_field": None},
]

HOSPITAL_ORDER = ["Hospital 1", "Hospital 2", "Hospital 3"]


def _require_columns(frame: pd.DataFrame, columns: list, file_name: str) -> None:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"{file_name} is missing required columns: {', '.join(missing)}")


def _parse_clock(raw_value, context: str):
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


def _parse_event_date(record: dict, spec: dict, context: str):
    """Return (date, original date text, clock text or None). Missing dates stay missing."""
    if spec["datetime_field"]:
        raw_value = record[spec["datetime_field"]]
        if is_missing(raw_value):
            return None, None, None
        text = str(raw_value).strip()
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError as exc:
            raise ValueError(
                f"{context}: {text!r} is not a valid YYYY-MM-DD HH:MM:SS value. The value was not replaced."
            ) from exc
        return parsed.date(), parsed.strftime("%Y-%m-%d"), parsed.strftime("%H:%M:%S")

    raw_date = record[spec["date_field"]]
    if is_missing(raw_date):
        return None, None, None
    date_text = str(raw_date).strip()
    try:
        parsed_date = datetime.strptime(date_text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(
            f"{context}: {date_text!r} is not a valid YYYY-MM-DD date. The value was not replaced."
        ) from exc
    clock = None
    if spec["time_field"]:
        clock = _parse_clock(record[spec["time_field"]], f"{context}, {spec['time_field']}")
    return parsed_date, date_text, clock


def read_included_events(source_dir: Path | None = None) -> tuple:
    """Read included clinical events and account for every source row.

    Duplicate source rows are kept. A row without a date is counted as undated
    and is not used to derive a visit date. No date is invented.
    """
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    events = []
    undated = []
    owners = {}
    rows_read = 0

    for spec in INCLUDED_EVENTS:
        file_name = spec["file_name"]
        frame = read_source_csv(source_dir / file_name)
        required = [spec["person_field"], spec["episode_field"]]
        if spec["datetime_field"]:
            required.append(spec["datetime_field"])
        else:
            required.append(spec["date_field"])
            if spec["time_field"]:
                required.append(spec["time_field"])
        _require_columns(frame, required, file_name)

        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            rows_read += 1
            context = f"{spec['hospital']} ({file_name}, row {row_number})"
            person_id = parse_person_id(record[spec["person_field"]], context)
            episode_id = parse_person_id(record[spec["episode_field"]], f"{context}, {spec['episode_field']}")
            owner = owners.get(episode_id)
            if owner is None:
                owners[episode_id] = (spec["hospital"], person_id, file_name, row_number)
            else:
                if owner[0] != spec["hospital"]:
                    raise ValueError(
                        f"Episode {episode_id} appears in {owner[0]} and {spec['hospital']}. "
                        "The original identifier was not changed."
                    )
                if owner[1] != person_id:
                    raise ValueError(
                        f"Episode {episode_id} belongs to person_id {owner[1]} and {person_id}. "
                        "The episode was not split or reassigned."
                    )

            event_date, date_text, clock = _parse_event_date(record, spec, context)
            located = {
                "hospital": spec["hospital"],
                "person_id": person_id,
                "episode_id": episode_id,
                "source_table": file_name,
                "source_row": row_number,
            }
            if event_date is None:
                undated.append(located)
                continue
            located["event_date"] = event_date
            located["date_text"] = date_text
            located["event_time"] = clock
            events.append(located)
    account = {
        "rows_read": rows_read,
        "undated": undated,
        "episodes_without_dates": _episodes_without_dates(events, undated),
    }
    return events, account


def _episodes_without_dates(events: list, undated: list) -> list:
    """Episodes that have source rows but no usable event date."""
    dated = {event["episode_id"] for event in events}
    grouped = {}
    for row in undated:
        if row["episode_id"] not in dated:
            grouped.setdefault(row["episode_id"], []).append(row)
    episodes = []
    for episode_id, rows in grouped.items():
        first = rows[0]
        episodes.append(
            {
                "episode_id": episode_id,
                "hospital": first["hospital"],
                "person_id": first["person_id"],
                "rows": rows,
            }
        )
    return episodes


def _describe_undated_episodes(episodes: list) -> str:
    details = []
    for episode in episodes[:8]:
        locations = ", ".join(
            f"{row['source_table']} row {row['source_row']}" for row in episode["rows"][:6]
        )
        details.append(
            f"episode {episode['episode_id']} ({episode['hospital']}, "
            f"person_id {episode['person_id']}): {locations}"
        )
    return "; ".join(details)


def _excluded_end_dates(source_dir: Path) -> dict:
    """Latest prescription end date per episode. These dates do not define the visit."""
    latest = {}
    for spec in EXCLUDED_END_DATES:
        frame = read_source_csv(source_dir / spec["file_name"])
        columns = [spec["episode_field"]]
        if spec["date_field"]:
            columns.append(spec["date_field"])
        if spec.get("datetime_field"):
            columns.append(spec["datetime_field"])
        _require_columns(frame, columns, spec["file_name"])
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({spec['file_name']}, row {row_number})"
            episode_id = parse_person_id(record[spec["episode_field"]], context)
            if spec.get("datetime_field"):
                raw_value = record[spec["datetime_field"]]
                if is_missing(raw_value):
                    continue
                text = str(raw_value).strip()
                try:
                    parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").date()
                except ValueError as exc:
                    raise ValueError(
                        f"{context}: excluded end {text!r} is not a valid datetime. The value was not replaced."
                    ) from exc
            else:
                raw_value = record[spec["date_field"]]
                if is_missing(raw_value):
                    continue
                text = str(raw_value).strip()
                try:
                    parsed = datetime.strptime(text, "%Y-%m-%d").date()
                except ValueError as exc:
                    raise ValueError(
                        f"{context}: excluded end {text!r} is not a valid date. The value was not replaced."
                    ) from exc
            current = latest.get(episode_id)
            if current is None or parsed > current:
                latest[episode_id] = parsed
    return latest


def build_visit_occurrence(source_dir: Path | None = None, events: list | None = None):
    """Return VISIT_OCCURRENCE and the included events used to derive it."""
    # Read source data
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    account = None
    if events is None:
        events, account = read_included_events(source_dir)
        if account["episodes_without_dates"]:
            raise ValueError(
                "An episode has clinical rows but no usable event date. "
                "No visit date was invented and the episode was not discarded. "
                + _describe_undated_episodes(account["episodes_without_dates"])
            )

    # Build OMOP records from the earliest and latest dated events of each episode
    grouped = {}
    first_seen = []
    for event in events:
        key = event["episode_id"]
        if key not in grouped:
            grouped[key] = []
            first_seen.append(key)
        grouped[key].append(event)

    rows = []
    for episode_id in first_seen:
        episode_events = grouped[episode_id]
        start_event = min(episode_events, key=lambda item: item["event_date"])
        end_event = max(episode_events, key=lambda item: item["event_date"])
        rows.append(
            {
                "visit_occurrence_id": episode_id,
                "person_id": episode_events[0]["person_id"],
                "visit_concept_id": 0,
                "visit_start_date": start_event["date_text"],
                "visit_start_datetime": pd.NA,
                "visit_end_date": end_event["date_text"],
                "visit_end_datetime": pd.NA,
                "visit_type_concept_id": 0,
                "provider_id": pd.NA,
                "care_site_id": pd.NA,
                "visit_source_value": pd.NA,
                "visit_source_concept_id": pd.NA,
                "admitted_from_concept_id": pd.NA,
                "admitted_from_source_value": pd.NA,
                "discharged_to_concept_id": pd.NA,
                "discharged_to_source_value": pd.NA,
                "preceding_visit_occurrence_id": pd.NA,
            }
        )

    hospital_rank = {hospital: index for index, hospital in enumerate(HOSPITAL_ORDER)}
    first_position = {episode_id: index for index, episode_id in enumerate(first_seen)}
    rows.sort(
        key=lambda row: (
            hospital_rank[grouped[row["visit_occurrence_id"]][0]["hospital"]],
            first_position[row["visit_occurrence_id"]],
        )
    )

    visits = pd.DataFrame(rows, columns=VISIT_COLUMNS)
    integer_columns = [
        "visit_occurrence_id",
        "person_id",
        "visit_concept_id",
        "visit_type_concept_id",
        "provider_id",
        "care_site_id",
        "visit_source_concept_id",
        "admitted_from_concept_id",
        "discharged_to_concept_id",
        "preceding_visit_occurrence_id",
    ]
    for column in integer_columns:
        visits[column] = visits[column].astype("Int64")
    for column in [
        "visit_start_date",
        "visit_start_datetime",
        "visit_end_date",
        "visit_end_datetime",
        "visit_source_value",
        "admitted_from_source_value",
        "discharged_to_source_value",
    ]:
        visits[column] = visits[column].astype("string")
    return visits, events, account


def _check(results: list, name: str, passed: bool, detail: str) -> None:
    results.append({"name": name, "passed": bool(passed), "detail": detail})


def validate_visit_occurrence(
    visit_df: pd.DataFrame,
    person_df: pd.DataFrame,
    events: list,
    source_dir: Path | None = None,
) -> tuple:
    """Return blocking checks and the visit counts by hospital."""
    # Validate the results against PERSON and the source episodes
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    results = []
    check = _check
    check(
        results,
        "VISIT_OCCURRENCE columns follow OMOP CDM v5.4",
        list(visit_df.columns) == VISIT_COLUMNS,
        ", ".join(visit_df.columns),
    )

    null_ids = int(visit_df["visit_occurrence_id"].isna().sum())
    duplicate_ids = int(visit_df["visit_occurrence_id"].duplicated().sum())
    check(
        results,
        "visit_occurrence_id is unique and not null",
        null_ids == 0 and duplicate_ids == 0 and len(visit_df) > 0,
        f"null={null_ids}, duplicates={duplicate_ids}, rows={len(visit_df)}",
    )
    for column in VISIT_REQUIRED:
        nulls = int(visit_df[column].isna().sum())
        check(results, f"VISIT_OCCURRENCE.{column} has no nulls", nulls == 0, f"null={nulls}")

    person_ids = set(person_df["person_id"].dropna().astype(int))
    visit_people = set(visit_df["person_id"].dropna().astype(int))
    missing_people = sorted(visit_people - person_ids)
    check(
        results,
        "Every VISIT_OCCURRENCE person_id exists in PERSON",
        not missing_people,
        "ok" if not missing_people else f"missing person_id values: {missing_people[:8]}",
    )

    order_problems = []
    for row in visit_df.itertuples(index=False):
        try:
            start = datetime.strptime(str(row.visit_start_date), "%Y-%m-%d").date()
            end = datetime.strptime(str(row.visit_end_date), "%Y-%m-%d").date()
        except ValueError:
            order_problems.append(f"visit_occurrence_id {row.visit_occurrence_id} has a non-ISO date")
            continue
        if end < start:
            order_problems.append(f"visit_occurrence_id {row.visit_occurrence_id} ends before it starts")
    check(
        results,
        "visit_end_date is on or after visit_start_date",
        not order_problems,
        "ok" if not order_problems else "; ".join(order_problems[:5]),
    )

    invented = []
    for column in ["visit_concept_id", "visit_type_concept_id"]:
        values = set(visit_df[column].dropna().astype(int))
        if values != {0}:
            invented.append(f"{column}={sorted(values)}")
    for column in VISIT_NULL_COLUMNS:
        if int(visit_df[column].notna().sum()) != 0:
            invented.append(f"{column} is not null")
    check(
        results,
        "No invented visit concept IDs or visit details",
        not invented,
        "visit_concept_id and visit_type_concept_id are 0; unknown fields are null"
        if not invented
        else "; ".join(invented),
    )

    reread, account = read_included_events(source_dir)
    undated_count = len(account["undated"])
    check(
        results,
        "Every included source row is dated or recorded as undated",
        account["rows_read"] == len(reread) + undated_count,
        f"rows read={account['rows_read']}, dated={len(reread)}, undated={undated_count}",
    )
    check(
        results,
        "Every episode has at least one usable event date",
        not account["episodes_without_dates"],
        "ok"
        if not account["episodes_without_dates"]
        else _describe_undated_episodes(account["episodes_without_dates"]),
    )
    bounds = {}
    hospitals = {}
    for event in reread:
        episode_id = event["episode_id"]
        hospitals.setdefault(episode_id, set()).add((event["hospital"], event["person_id"]))
        current = bounds.get(episode_id)
        if current is None:
            bounds[episode_id] = [event["event_date"], event["event_date"], event["date_text"], event["date_text"]]
        else:
            if event["event_date"] < current[0]:
                current[0] = event["event_date"]
                current[2] = event["date_text"]
            if event["event_date"] > current[1]:
                current[1] = event["event_date"]
                current[3] = event["date_text"]

    ownership_problems = [
        f"episode {episode_id} has {len(owners)} patient or hospital assignments"
        for episode_id, owners in hospitals.items()
        if len(owners) != 1
    ]
    check(
        results,
        "Each episode belongs to one patient and one hospital",
        not ownership_problems,
        "ok" if not ownership_problems else "; ".join(ownership_problems[:5]),
    )

    output_ids = set(visit_df["visit_occurrence_id"].dropna().astype(int))
    source_ids = set(bounds)
    lost = sorted(source_ids - output_ids)
    extra = sorted(output_ids - source_ids)
    check(
        results,
        "No episode was lost or added",
        not lost and not extra and output_ids == source_ids,
        "ok" if not lost and not extra else f"lost={lost[:5]}, extra={extra[:5]}",
    )

    by_id = {int(row.visit_occurrence_id): row for row in visit_df.itertuples(index=False)}
    date_problems = []
    person_problems = []
    for episode_id, (start, end, start_text, end_text) in bounds.items():
        row = by_id.get(episode_id)
        if row is None:
            continue
        if str(row.visit_start_date) != start_text or str(row.visit_end_date) != end_text:
            date_problems.append(
                f"episode {episode_id} dates {row.visit_start_date}..{row.visit_end_date} "
                f"do not match included events {start_text}..{end_text}"
            )
        owner = next(iter(hospitals[episode_id]))
        if int(row.person_id) != owner[1]:
            person_problems.append(f"episode {episode_id} person_id was changed")
    check(
        results,
        "Visit dates match the earliest and latest included event dates",
        not date_problems,
        "ok" if not date_problems else "; ".join(date_problems[:5]),
    )
    check(
        results,
        "Visit person_id matches the source episode",
        not person_problems,
        "ok" if not person_problems else "; ".join(person_problems[:5]),
    )

    excluded = _excluded_end_dates(source_dir)
    used_end_dates = []
    for episode_id, end_date in excluded.items():
        included_end = bounds.get(episode_id)
        row = by_id.get(episode_id)
        if included_end is None or row is None:
            continue
        if end_date > included_end[1] and str(row.visit_end_date) == end_date.isoformat():
            used_end_dates.append(episode_id)
    check(
        results,
        "Prescription end dates are not used as visit dates",
        not used_end_dates,
        "ok" if not used_end_dates else f"episodes: {used_end_dates[:8]}",
    )

    same_events = len(reread) == len(events)
    check(
        results,
        "Included clinical rows were not dropped before the visit dates were derived",
        same_events,
        f"build events={len(events)}, reread events={len(reread)}",
    )

    visits_by_hospital = {hospital: 0 for hospital in HOSPITAL_ORDER}
    for episode_id, owners in hospitals.items():
        if len(owners) == 1:
            visits_by_hospital[next(iter(owners))[0]] += 1
    return results, visits_by_hospital
