"""Record source data-quality warnings without changing the clinical rows.

The 30-day cutoff is a project review flag. It is not an OMOP rule.
Later CDM tables can append issues with the same columns.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from death import DEATH_SOURCES, parse_clock_time
from person import SOURCE_DIR, is_missing, parse_iso_date, parse_person_id, read_source_csv

ISSUE_COLUMNS = [
    "severity",
    "issue_category",
    "issue_type",
    "hospital",
    "person_id",
    "visit_occurrence_id",
    "source_table",
    "source_row",
    "event_datetime",
    "description",
]

ISSUE_TYPE_ORDER = [
    "EVENT_AFTER_DEATH",
    "VISIT_START_AFTER_DEATH",
    "VISIT_END_AFTER_DEATH",
    "LONG_VISIT_DURATION",
    "LONG_GAP_BETWEEN_EVENTS",
    "EVENT_WITHOUT_DATE",
    "CONDITION_UNMAPPED",
    "DIAGNOSIS_CODE_NOT_FOUND",
    "DIAGNOSIS_DESCRIPTION_MISMATCH",
    "DIAGNOSIS_POSSIBLE_DUPLICATE",
    "MAPPING_TARGET_UNRESOLVED",
    "HISTORICAL_MAPPING_USED",
    "MEASUREMENT_UNMAPPED",
    "MEASUREMENT_UNIT_UNMAPPED",
    "MEASUREMENT_UNIT_MISSING",
    "MEASUREMENT_EXACT_DUPLICATE",
    "MEASUREMENT_FLAG_RANGE_MISMATCH",
    "MEASUREMENT_REFERENCE_RANGE_INVALID",
    "DRUG_UNMAPPED",
    "DRUG_CODE_NOT_FOUND",
    "DRUG_MAPPING_AMBIGUOUS",
    "DRUG_MAPPING_TARGET_UNRESOLVED",
    "DRUG_HISTORICAL_MAPPING_USED",
    "DRUG_DESCRIPTION_MISMATCH",
    "DRUG_ROUTE_UNMAPPED",
    "DRUG_POSSIBLE_DUPLICATE",
    "DRUG_END_AFTER_DEATH",
]

# Project review flag, not an OMOP CDM rule.
PROJECT_REVIEW_DAYS = 30


def issue_frame(rows: list) -> pd.DataFrame:
    """Return issues in the shared column order. Empty cells stay null."""
    frame = pd.DataFrame(rows, columns=ISSUE_COLUMNS)
    for column in ["person_id", "visit_occurrence_id", "source_row"]:
        frame[column] = frame[column].astype("Int64")
    for column in ["severity", "issue_category", "issue_type", "hospital", "source_table", "event_datetime", "description"]:
        frame[column] = frame[column].astype("string")
    return frame


def load_death_index(source_dir: Path | None = None) -> dict:
    """Map person_id to the source death date and, when recorded, the original time."""
    source_dir = SOURCE_DIR if source_dir is None else Path(source_dir)
    deaths = {}
    for spec in DEATH_SOURCES:
        frame = read_source_csv(source_dir / spec["file_name"])
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            context = f"{spec['hospital']} ({spec['file_name']}, row {row_number})"
            person_id = parse_person_id(record[spec["id_field"]], context)
            death = parse_iso_date(record[spec["death_field"]], f"{context}, {spec['death_field']}")
            if death is None:
                continue
            clock = None
            if spec["time_field"] and not is_missing(record[spec["time_field"]]):
                clock = parse_clock_time(record[spec["time_field"]], f"{context}, {spec['time_field']}")
            deaths[person_id] = {
                "hospital": spec["hospital"],
                "death_date": death.date(),
                "death_time": clock,
            }
    return deaths


def _event_after_death(event: dict, death: dict) -> bool:
    """Use both clocks only when the event and the death have a time. Otherwise compare dates."""
    if event["event_time"] and death["death_time"]:
        event_clock = datetime.strptime(event["event_time"], "%H:%M:%S").time()
        death_clock = datetime.strptime(death["death_time"], "%H:%M:%S").time()
        return datetime.combine(event["event_date"], event_clock) > datetime.combine(death["death_date"], death_clock)
    return event["event_date"] > death["death_date"]


def _event_datetime_text(event: dict) -> str:
    if event["event_time"]:
        return f"{event['date_text']} {event['event_time']}"
    return event["date_text"]


def _blank_issue(issue_type: str, hospital: str, person_id: int, episode_id: int, description: str) -> dict:
    return {
        "severity": "WARNING",
        "issue_category": "SOURCE",
        "issue_type": issue_type,
        "hospital": hospital,
        "person_id": person_id,
        "visit_occurrence_id": episode_id,
        "source_table": pd.NA,
        "source_row": pd.NA,
        "event_datetime": pd.NA,
        "description": description,
    }


def collect_visit_issues(
    events: list,
    deaths: dict,
    threshold_days: int = PROJECT_REVIEW_DAYS,
    undated_events: list | None = None,
) -> pd.DataFrame:
    """Build visit warnings. One row per affected event, or one row per episode and issue type."""
    rows = []
    for event in undated_events or []:
        rows.append(
            {
                "severity": "WARNING",
                "issue_category": "SOURCE",
                "issue_type": "EVENT_WITHOUT_DATE",
                "hospital": event["hospital"],
                "person_id": event["person_id"],
                "visit_occurrence_id": event["episode_id"],
                "source_table": event["source_table"],
                "source_row": event["source_row"],
                "event_datetime": pd.NA,
                "description": "Clinical event has no date, so it was not used to derive the visit dates.",
            }
        )
    grouped = {}
    for event in events:
        death = deaths.get(event["person_id"])
        if death is not None and _event_after_death(event, death):
            rows.append(
                {
                    "severity": "WARNING",
                    "issue_category": "SOURCE",
                    "issue_type": "EVENT_AFTER_DEATH",
                    "hospital": event["hospital"],
                    "person_id": event["person_id"],
                    "visit_occurrence_id": event["episode_id"],
                    "source_table": event["source_table"],
                    "source_row": event["source_row"],
                    "event_datetime": _event_datetime_text(event),
                    "description": "Clinical event is after the recorded death.",
                }
            )
        grouped.setdefault(event["episode_id"], []).append(event)

    for episode_id, episode_events in grouped.items():
        hospital = episode_events[0]["hospital"]
        person_id = episode_events[0]["person_id"]
        start = min(event["event_date"] for event in episode_events)
        end = max(event["event_date"] for event in episode_events)
        death = deaths.get(person_id)
        if death is not None and start > death["death_date"]:
            rows.append(
                _blank_issue(
                    "VISIT_START_AFTER_DEATH",
                    hospital,
                    person_id,
                    episode_id,
                    "Visit start date is after the recorded death.",
                )
            )
        if death is not None and end > death["death_date"]:
            rows.append(
                _blank_issue(
                    "VISIT_END_AFTER_DEATH",
                    hospital,
                    person_id,
                    episode_id,
                    "Visit end date is after the recorded death.",
                )
            )
        span_days = (end - start).days
        if span_days > threshold_days:
            rows.append(
                _blank_issue(
                    "LONG_VISIT_DURATION",
                    hospital,
                    person_id,
                    episode_id,
                    f"Observed visit span is {span_days} days. "
                    f"The {threshold_days}-day cutoff is a project review flag, not an OMOP rule.",
                )
            )

        ordered = sorted(episode_events, key=lambda item: (item["event_date"], item["event_time"] or "", item["source_row"]))
        largest = None
        for earlier, later in zip(ordered, ordered[1:]):
            gap_days = (later["event_date"] - earlier["event_date"]).days
            if largest is None or gap_days > largest[0]:
                largest = (gap_days, earlier, later)
        if largest is not None and largest[0] > threshold_days:
            gap_days, earlier, later = largest
            issue = _blank_issue(
                "LONG_GAP_BETWEEN_EVENTS",
                hospital,
                person_id,
                episode_id,
                f"Largest consecutive event gap is {gap_days} days, "
                f"from {earlier['date_text']} to {later['date_text']}. "
                f"The {threshold_days}-day cutoff is a project review flag, not an OMOP rule.",
            )
            issue["source_table"] = later["source_table"]
            issue["source_row"] = later["source_row"]
            issue["event_datetime"] = _event_datetime_text(later)
            rows.append(issue)

    type_rank = {name: index for index, name in enumerate(ISSUE_TYPE_ORDER)}
    rows.sort(
        key=lambda item: (
            type_rank[item["issue_type"]],
            item["hospital"],
            item["visit_occurrence_id"],
            item["source_row"] if not pd.isna(item["source_row"]) else -1,
        )
    )
    return issue_frame(rows)
