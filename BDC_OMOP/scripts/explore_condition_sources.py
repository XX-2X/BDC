"""Describe diagnosis, drug, laboratory, and vital-sign source files.

This script does not transform data and does not assign OMOP concept IDs.
Run from the project root: python scripts/explore_condition_sources.py
"""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from death import DEATH_SOURCES
from person import SOURCE_DIR, is_missing, parse_iso_date, parse_person_id, read_source_csv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "output"

DIAGNOSIS_FILES = [
    {
        "hospital": "Hospital 1",
        "file_name": "diagnosticos_hospital1.csv",
        "person_field": "NHC",
        "episode_field": "idEpisodi",
        "terminology_field": "Codificacion",
        "code_field": "Codigo_diagnostico",
        "description_field": "Descripcion_diagnostico",
        "date_field": "FechaDiag",
        "time_field": "HoraDiag",
        "datetime_field": None,
        "extra_fields": ["NumDiag", "Tipo_diagnostico"],
    },
    {
        "hospital": "Hospital 2",
        "file_name": "diagnosticos_hospital2.csv",
        "person_field": "paciente_id",
        "episode_field": "episodio_id",
        "terminology_field": "terminologia",
        "code_field": "codigo",
        "description_field": "text_diagnostico",
        "date_field": None,
        "time_field": None,
        "datetime_field": "fecha_hora_diagnostico",
        "extra_fields": [],
    },
    {
        "hospital": "Hospital 3",
        "file_name": "diagnosticos_hospital3.csv",
        "person_field": "id_px",
        "episode_field": "id_epi",
        "terminology_field": "catalogo",
        "code_field": "codi_dx",
        "description_field": None,
        "date_field": "fecha_dx",
        "time_field": None,
        "datetime_field": None,
        "extra_fields": ["id_dx"],
    },
]


def text_or_blank(value) -> str:
    if is_missing(value):
        return ""
    return str(value).strip()


def code_shape(code: str) -> str:
    if not code:
        return "missing"
    if any(character.isspace() for character in code):
        return "contains space"
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.")
    if any(character not in allowed for character in code):
        return "other characters"
    has_digit = any(character.isdigit() for character in code)
    has_letter = any(character.isalpha() for character in code)
    has_dot = "." in code
    if has_digit and not has_letter and not has_dot:
        return "digits"
    if has_digit and not has_letter and has_dot:
        return "digits and dots"
    if has_letter and has_digit:
        return "letters and digits"
    if has_letter and not has_digit:
        return "letters"
    return "other"


def parse_event(record: dict, spec: dict):
    """Return (date, clock or None). Missing stays missing. Invalid values are reported by the caller."""
    if spec["datetime_field"]:
        raw_value = record[spec["datetime_field"]]
        if is_missing(raw_value):
            return None, None, False
        text = str(raw_value).strip()
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None, None, True
        return parsed.date(), parsed.strftime("%H:%M:%S"), False
    raw_date = record[spec["date_field"]]
    if is_missing(raw_date):
        return None, None, False
    date_text = str(raw_date).strip()
    try:
        parsed_date = datetime.strptime(date_text, "%Y-%m-%d").date()
    except ValueError:
        return None, None, True
    clock = None
    if spec["time_field"] and not is_missing(record[spec["time_field"]]):
        clock_text = str(record[spec["time_field"]]).strip()
        try:
            datetime.strptime(clock_text, "%H:%M:%S")
        except ValueError:
            return parsed_date, None, True
        clock = clock_text
    return parsed_date, clock, False


def load_people():
    people = {}
    for spec in [
        {"hospital": "Hospital 1", "file_name": "paciente_hospital1.csv", "id_field": "NHC", "birth_field": "FecNaci"},
        {"hospital": "Hospital 2", "file_name": "paciente_hospital2.csv", "id_field": "paciente_id", "birth_field": "fecha_nacim"},
        {"hospital": "Hospital 3", "file_name": "paciente_hospital3.csv", "id_field": "id_px", "birth_field": "fecha_birth"},
    ]:
        frame = read_source_csv(SOURCE_DIR / spec["file_name"])
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            person_id = parse_person_id(record[spec["id_field"]], f"{spec['file_name']} row {row_number}")
            birth = parse_iso_date(record[spec["birth_field"]], f"{spec['file_name']} row {row_number}")
            people[person_id] = {"hospital": spec["hospital"], "birth": None if birth is None else birth.date()}
    return people


def load_deaths():
    deaths = {}
    for spec in DEATH_SOURCES:
        frame = read_source_csv(SOURCE_DIR / spec["file_name"])
        for row_number, record in enumerate(frame.to_dict(orient="records"), start=2):
            person_id = parse_person_id(record[spec["id_field"]], f"{spec['file_name']} row {row_number}")
            death = parse_iso_date(record[spec["death_field"]], f"{spec['file_name']} row {row_number}")
            if death is None:
                continue
            clock = None
            if spec["time_field"] and not is_missing(record[spec["time_field"]]):
                clock = str(record[spec["time_field"]]).strip()
            deaths[person_id] = {"death": death.date(), "clock": clock}
    return deaths


def load_visits():
    frame = pd.read_csv(OUTPUT_DIR / "VISIT_OCCURRENCE.csv", dtype=str, keep_default_na=False)
    visits = {}
    for record in frame.to_dict(orient="records"):
        visits[int(record["visit_occurrence_id"])] = int(record["person_id"])
    return visits


def print_counter(title: str, counter: Counter, limit: int = 20) -> None:
    print(title)
    if not counter:
        print("  none")
        return
    for key, count in counter.most_common(limit):
        print(f"  {count:6d}  {key}")
    remaining = len(counter) - limit
    if remaining > 0:
        print(f"  ... {remaining} more distinct values")


def analyse_diagnoses(people: dict, deaths: dict, visits: dict) -> None:
    print("=== DIAGNOSIS FILES ===")
    all_codes = defaultdict(set)
    for spec in DIAGNOSIS_FILES:
        frame = read_source_csv(SOURCE_DIR / spec["file_name"])
        records = frame.to_dict(orient="records")
        print(f"\n## {spec['hospital']} {spec['file_name']}")
        print(f"rows {len(records)}")
        print("columns " + ", ".join(frame.columns))
        terminology_counts = Counter()
        shape_by_terminology = defaultdict(Counter)
        length_by_terminology = defaultdict(Counter)
        missing_code = 0
        missing_description = 0
        missing_terminology = 0
        missing_date = 0
        invalid_date = 0
        with_time = 0
        descriptions_by_code = defaultdict(set)
        codes_by_description = defaultdict(set)
        exact_rows = Counter()
        clinical_key = Counter()
        person_missing = 0
        episode_missing = 0
        person_mismatch = 0
        before_birth = 0
        after_death = 0
        patients = set()
        episodes = set()
        extra_examples = {field: Counter() for field in spec["extra_fields"]}

        for row_number, record in enumerate(records, start=2):
            exact_rows[tuple(record.get(column, "") for column in frame.columns)] += 1
            terminology = text_or_blank(record[spec["terminology_field"]])
            code = text_or_blank(record[spec["code_field"]])
            description = text_or_blank(record[spec["description_field"]]) if spec["description_field"] else ""
            if not terminology:
                missing_terminology += 1
                terminology = "(missing)"
            terminology_counts[terminology] += 1
            if not code:
                missing_code += 1
            shape_by_terminology[terminology][code_shape(code)] += 1
            length_by_terminology[terminology][len(code)] += 1
            if spec["description_field"] and not description:
                missing_description += 1
            if code:
                descriptions_by_code[(terminology, code)].add(description)
                all_codes[(spec["hospital"], terminology)].add(code)
            if description:
                codes_by_description[(terminology, description)].add(code)
            person_id = parse_person_id(record[spec["person_field"]], f"{spec['file_name']} row {row_number}")
            episode_id = parse_person_id(record[spec["episode_field"]], f"{spec['file_name']} row {row_number}")
            patients.add(person_id)
            episodes.add(episode_id)
            event_date, clock, invalid = parse_event(record, spec)
            if invalid:
                invalid_date += 1
            elif event_date is None:
                missing_date += 1
            else:
                if clock:
                    with_time += 1
                birth = people.get(person_id, {}).get("birth")
                if birth is not None and event_date < birth:
                    before_birth += 1
                death = deaths.get(person_id)
                if death is not None:
                    if clock and death["clock"]:
                        event_clock = datetime.strptime(clock, "%H:%M:%S").time()
                        death_clock = datetime.strptime(death["clock"], "%H:%M:%S").time()
                        later = datetime.combine(event_date, event_clock) > datetime.combine(death["death"], death_clock)
                    else:
                        later = event_date > death["death"]
                    if later:
                        after_death += 1
            if person_id not in people:
                person_missing += 1
            visit_person = visits.get(episode_id)
            if visit_person is None:
                episode_missing += 1
            elif visit_person != person_id:
                person_mismatch += 1
            clinical_key[(person_id, episode_id, terminology, code, event_date.isoformat() if event_date else "", clock or "")] += 1
            for field in spec["extra_fields"]:
                extra_examples[field][text_or_blank(record[field]) or "(missing)"] += 1

        print(f"patients {len(patients)} episodes {len(episodes)}")
        print_counter("terminology", terminology_counts, 30)
        print(f"missing terminology {missing_terminology}")
        print(f"missing code {missing_code}")
        print(f"missing description {missing_description if spec['description_field'] else 'no description column'}")
        print(f"missing date {missing_date} invalid date or time {invalid_date} rows with time {with_time}")
        print(f"person not in PERSON {person_missing}")
        print(f"episode not in VISIT_OCCURRENCE {episode_missing}")
        print(f"diagnosis person differs from visit person {person_mismatch}")
        print(f"date before birth {before_birth}")
        print(f"date after death {after_death}")
        exact_duplicate_rows = sum(count - 1 for count in exact_rows.values() if count > 1)
        exact_duplicate_groups = sum(count > 1 for count in exact_rows.values())
        clinical_extra = sum(count - 1 for count in clinical_key.values() if count > 1)
        clinical_groups = sum(count > 1 for count in clinical_key.values())
        print(f"exact duplicate groups {exact_duplicate_groups} extra exact rows {exact_duplicate_rows}")
        print(f"same patient episode terminology code date time groups {clinical_groups} extra rows {clinical_extra}")
        multi_description = [(key, values) for key, values in descriptions_by_code.items() if len(values) > 1]
        multi_code = [(key, values) for key, values in codes_by_description.items() if len(values) > 1]
        print(f"codes with more than one description {len(multi_description)}")
        for (terminology, code), values in sorted(multi_description, key=lambda item: (-len(item[1]), item[0][1]))[:12]:
            shown = " | ".join(sorted(values)[:4])
            print(f"  {terminology} {code} descriptions={len(values)} {shown}")
        print(f"descriptions with more than one code {len(multi_code)}")
        for (terminology, description), values in sorted(multi_code, key=lambda item: (-len(item[1]), item[0][1]))[:12]:
            shown = ", ".join(sorted(values)[:8])
            print(f"  {terminology} {description!r} codes={len(values)} {shown}")
        for terminology, shapes in shape_by_terminology.items():
            print(f"shapes {terminology}: " + ", ".join(f"{name}={count}" for name, count in shapes.most_common()))
            lengths = length_by_terminology[terminology]
            print(
                f"  code length min {min(lengths)} max {max(lengths)} "
                + ", ".join(f"{length}:{count}" for length, count in sorted(lengths.items()))
            )
            leading_zero = 0
            for (term, code) in descriptions_by_code:
                if term == terminology and code[:1] == "0":
                    leading_zero += 1
            print(f"  distinct codes starting with 0: {leading_zero}")
        for field, counter in extra_examples.items():
            print_counter(field, counter, 25)
            print(f"  distinct {field} {len(counter)}")

    print("\n## code text shared by more than one hospital or terminology")
    code_locations = defaultdict(set)
    for (hospital, terminology), codes in all_codes.items():
        for code in codes:
            code_locations[code].add((hospital, terminology))
    shared = {code: locations for code, locations in code_locations.items() if len(locations) > 1}
    print(f"shared distinct code strings {len(shared)}")
    for code, locations in sorted(shared.items(), key=lambda item: (-len(item[1]), item[0]))[:20]:
        shown = "; ".join(f"{hospital}/{terminology}" for hospital, terminology in sorted(locations))
        print(f"  {code}: {shown}")


def summarise_column(frame: pd.DataFrame, column: str) -> None:
    values = [text_or_blank(value) for value in frame[column]]
    missing = sum(not value for value in values)
    present = [value for value in values if value]
    shapes = Counter(code_shape(value) for value in values)
    lengths = Counter(len(value) for value in present)
    print(f"  {column}: rows {len(values)} missing {missing} distinct {len(set(present))}")
    print("    shapes " + ", ".join(f"{name}={count}" for name, count in shapes.most_common()))
    if lengths:
        print(
            f"    length min {min(lengths)} max {max(lengths)} "
            + ", ".join(f"{length}:{count}" for length, count in sorted(lengths.items())[:12])
        )
    print("    most frequent: " + "; ".join(f"{value} ({count})" for value, count in Counter(present).most_common(8)))


def analyse_optional_domains() -> None:
    print("\n=== OPTIONAL DOMAIN SOURCE COLUMNS ===")
    files = {
        "drugs": [
            ("farmacos_hospital1.csv", ["code_ATC", "Local_Drugname", "Descripcion_farmaco", "idViaAdm", "FrecUso", "DiaSumMin", "DiaSumMax"]),
            ("farmacos_hospital2.csv", ["codigo_atc", "text_farmaco", "via_administracion", "frecuencia_farmaco"]),
            ("farmacos_hospital3.csv", ["codi_snomed", "nom_drug", "frec_snomed", "route_snomed"]),
        ],
        "laboratory": [
            ("laboratorio_hospital1.csv", ["codigo_local_lab", "descripcion_local_lab", "Unidades", "Normalidad"]),
            ("laboratorio_hospital2.csv", ["analitica_loinc", "text_analitica", "unidad_lab"]),
            ("laboratorio_hospital3.csv", ["idreflab_local", "uni_lab", "fuera_de_rango"]),
        ],
        "vital signs": [
            ("signos_vitales_hospital1.csv", ["codigo_nebraska_sv", "valor_sv"]),
            ("signos_vitales_hospital2.csv", ["signo_vital_local", "resultado_signo_vital"]),
            ("signos_vitales_hospital3.csv", ["snomed_sv", "resultado_sv"]),
        ],
    }
    for domain, specs in files.items():
        print(f"\n## {domain}")
        for file_name, columns in specs:
            frame = read_source_csv(SOURCE_DIR / file_name)
            print(f"{file_name} rows {len(frame)} columns {', '.join(frame.columns)}")
            for column in columns:
                summarise_column(frame, column)


def main() -> None:
    people = load_people()
    deaths = load_deaths()
    visits = load_visits()
    print(f"PERSON source rows {len(people)} DEATH source rows {len(deaths)} VISIT_OCCURRENCE rows {len(visits)}")
    analyse_diagnoses(people, deaths, visits)
    analyse_optional_domains()


if __name__ == "__main__":
    main()
