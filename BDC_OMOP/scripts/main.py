"""Run the ETL for the six implemented OMOP tables:
PERSON, DEATH, VISIT_OCCURRENCE, CONDITION_OCCURRENCE, MEASUREMENT and DRUG_EXPOSURE.

Validate the results and export the CSV files.

Run from the project root:

    python scripts/main.py
"""

# Standard library
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# Data processing
import pandas as pd

# Shared hashing helper (used for Athena package and the execution manifest)
from assess_semantics import sha256_file

# Table builders and table-specific validators
from condition_occurrence import build_condition_occurrence, validate_condition_occurrence
from death import build_death, validate_death
from drug_exposure import build_drug_exposure, validate_drug_exposure
from measurement import build_measurement, validate_measurement
from person import SOURCE_DIR, build_person, validate_person
from visit_occurrence import build_visit_occurrence, validate_visit_occurrence

# Data-quality warning helpers
from data_quality import ISSUE_TYPE_ORDER, collect_visit_issues, issue_frame, load_death_index

# Athena vocabulary location
from vocabulary import find_vocabulary_zip

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"

# Expected visit and warning counts for this dataset (regression only; never create rows)
EXPECTED_VISITS_BY_HOSPITAL = {"Hospital 1": 675, "Hospital 2": 591, "Hospital 3": 559}
EXPECTED_VISIT_ROWS = 1825
EXPECTED_WARNINGS_BY_HOSPITAL = {
    "EVENT_AFTER_DEATH": {"Hospital 1": 2446, "Hospital 2": 1630, "Hospital 3": 2306},
    "VISIT_START_AFTER_DEATH": {"Hospital 1": 61, "Hospital 2": 25, "Hospital 3": 43},
    "VISIT_END_AFTER_DEATH": {"Hospital 1": 61, "Hospital 2": 26, "Hospital 3": 43},
    "LONG_VISIT_DURATION": {"Hospital 1": 10, "Hospital 2": 5, "Hospital 3": 6},
    "LONG_GAP_BETWEEN_EVENTS": {"Hospital 1": 3, "Hospital 2": 0, "Hospital 3": 2},
}

BANNED_NULL_TOKENS = {"None", "nan", "NaN", "NULL", "<NA>", "NaT"}
DOCUMENTED_VOCABULARY_SHA256 = "c2cea6ab1339959d5b097c212a68462e879e72315046103f72d36c0f08f67248"


def check(results: list, name: str, passed: bool, detail: str, blocking: bool = True) -> None:
    """Record a validation result and whether failure blocks export."""
    results.append({"name": name, "passed": bool(passed), "detail": detail, "blocking": blocking})


def check_with(results: list):
    """Adapt check() for validators that expect a callback."""
    def _record(name: str, passed: bool, detail: str, blocking: bool = True) -> None:
        check(results, name, passed, detail, blocking=blocking)
    return _record


def export_table(frame: pd.DataFrame, path: Path) -> None:
    """Write a CSV with empty fields for missing values and LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    exported = frame.copy()
    for column in exported.columns:
        exported[column] = exported[column].astype("string").fillna("")
    # Always use LF so Windows and Linux produce the same bytes
    exported.to_csv(path, index=False, lineterminator="\n")


def publish_tables(frames: list[tuple[pd.DataFrame, Path]]) -> list:
    """Validate temporary CSV files before replacing the existing outputs."""
    staged = []
    for frame, path in frames:
        temporary = path.with_suffix(path.suffix + ".tmp")
        export_table(frame, temporary)
        staged.append((temporary, path))

    checks = validate_exports([temporary for temporary, _path in staged])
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


def validate_exports(paths: list) -> list:
    """Reject CSV cells that store null tokens as text."""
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


def _check_visit_reference(
    results: list,
    visit_df: pd.DataFrame,
    issues_df: pd.DataFrame,
    visits_by_hospital: dict,
) -> None:
    """Compare visit and warning counts with the recorded dataset totals."""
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
    """Print counts, validation results, and a short sample of each core table."""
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
        print(
            f"Structural validation failures: {blocking_failed}. "
            "No source value was imputed to force a check to pass."
        )
    if regression_failed:
        print(
            f"Regression differences: {regression_failed}. "
            "These compare the current dataset with recorded counts. "
            "They are not CDM integrity errors and do not block export."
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


def main() -> int:
    # Build all tables first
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

    # Merge data-quality warnings from all domains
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

    # Table-specific validation, then shared checks kept in main
    checks = []
    checks.extend(validate_person(person_df))
    checks.extend(validate_death(death_df, person_df))
    checks.extend(visit_checks)
    _check_visit_reference(checks, visit_df, issues_df, visits_by_hospital)
    validate_condition_occurrence(
        condition_df, lineage_df, person_df, visit_df, store, condition_stats, check_with(checks)
    )
    validate_measurement(
        measurement_df, measurement_lineage_df, person_df, visit_df, store, measurement_stats, check_with(checks)
    )
    validate_drug_exposure(
        drug_df, drug_lineage_df, person_df, visit_df, store, drug_stats, check_with(checks)
    )
    vocabulary_sha = sha256_file(find_vocabulary_zip())
    check(
        checks,
        "Athena package SHA-256 matches the documented package",
        vocabulary_sha == DOCUMENTED_VOCABULARY_SHA256,
        vocabulary_sha,
    )

    blocking_failed = [item for item in checks if item.get("blocking", True) and not item["passed"]]
    if blocking_failed:
        print(
            "ETL stopped before export because a structural validation failed. "
            "Output CSV files were not written or overwritten."
        )
        print_report(
            person_df, death_df, checks, [], visit_df, issues_df,
            condition_df, condition_stats, measurement_stats, drug_stats,
        )
        return 1

    # Export through temporary files so a failed check never replaces existing CSVs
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
    published = (
        [path for _frame, path in frames]
        if all(item["passed"] or not item.get("blocking", True) for item in export_checks)
        else []
    )
    if not published:
        print(
            "ETL stopped before replacing outputs because an export check failed. "
            "Existing files were left unchanged."
        )
    print_report(
        person_df, death_df, checks, published, visit_df, issues_df,
        condition_df, condition_stats, measurement_stats, drug_stats,
    )
    structural_ok = all(item["passed"] or not item.get("blocking", True) for item in checks)
    if structural_ok and published:
        write_execution_manifest(checks, published)
    return 0 if structural_ok else 1


if __name__ == "__main__":
    sys.exit(main())
