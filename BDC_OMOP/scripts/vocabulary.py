"""Read an Athena vocabulary bundle once and answer OMOP lookups from memory.

concept_code stays text. concept_id is the numeric OMOP identifier.
The two are never substituted for each other.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VOCABULARY_DIR = PROJECT_ROOT / "data" / "vocabulary"
AS_OF_DATE = "20261129"

MAP_RELATIONSHIPS = ("Maps to", "Maps to value")


@dataclass(frozen=True)
class Concept:
    concept_id: int
    concept_name: str
    domain_id: str
    vocabulary_id: str
    concept_class_id: str
    standard_concept: str
    concept_code: str
    valid_start_date: str
    valid_end_date: str
    invalid_reason: str

    def is_current(self, as_of: str = AS_OF_DATE) -> bool:
        return (
            self.invalid_reason == ""
            and self.valid_start_date <= as_of
            and self.valid_end_date >= as_of
        )

    def is_standard(self, as_of: str = AS_OF_DATE) -> bool:
        return self.standard_concept == "S" and self.is_current(as_of)


@dataclass(frozen=True)
class ConceptRelationship:
    concept_id_1: int
    concept_id_2: int
    relationship_id: str
    valid_start_date: str
    valid_end_date: str
    invalid_reason: str

    def is_current(self, as_of: str = AS_OF_DATE) -> bool:
        return (
            self.invalid_reason == ""
            and self.valid_start_date <= as_of
            and self.valid_end_date >= as_of
        )


def find_vocabulary_zip(directory: Path = VOCABULARY_DIR) -> Path:
    zips = sorted(directory.glob("*.zip"))
    if len(zips) != 1:
        names = ", ".join(path.name for path in zips) or "(none)"
        raise FileNotFoundError(f"Expected one vocabulary zip in {directory}. Found: {names}")
    return zips[0]


def _open_tsv(zip_path: Path, member: str):
    archive = zipfile.ZipFile(zip_path)
    raw = archive.open(member, "r")
    text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
    reader = csv.reader(text, delimiter="\t")
    header = next(reader)
    if header and header[0].startswith("\ufeff"):
        header[0] = header[0].lstrip("\ufeff")
    return archive, text, reader, header


def _read_small_table(zip_path: Path, member: str) -> list[dict[str, str]]:
    archive, text, reader, header = _open_tsv(zip_path, member)
    try:
        return [dict(zip(header, row)) for row in reader]
    finally:
        text.close()
        archive.close()


def _norm_name(value: str) -> str:
    return " ".join(value.casefold().split())


class VocabularyStore:
    """Index of the concept rows, maps, and synonyms needed for a lookup set.

    Large files are streamed once per index method. Later lookups do not
    read them again.
    """

    def __init__(self, zip_path: Path | None = None, as_of: str = AS_OF_DATE):
        self.zip_path = Path(zip_path) if zip_path else find_vocabulary_zip()
        self.as_of = as_of
        self.vocabularies: list[dict[str, str]] = []
        self.domains: list[dict[str, str]] = []
        self.concept_classes: list[dict[str, str]] = []
        self.vocabulary_row_counts: Counter[str] = Counter()
        self._by_vocab_code: dict[tuple[str, str], list[Concept]] = {}
        self._by_id: dict[int, Concept] = {}
        self._relationships: dict[int, list[ConceptRelationship]] = {}
        self._synonyms: dict[int, list[tuple[str, str]]] = {}
        self.name_hits: dict[str, list[Concept]] = {}
        self.synonym_name_hits: dict[str, list[tuple[int, str]]] = {}
        self.malformed_rows = Counter()

    def load_metadata(self) -> None:
        self.vocabularies = _read_small_table(self.zip_path, "VOCABULARY.csv")
        self.domains = _read_small_table(self.zip_path, "DOMAIN.csv")
        self.concept_classes = _read_small_table(self.zip_path, "CONCEPT_CLASS.csv")

    def index_concepts(
        self,
        keys: set[tuple[str, str]] | None = None,
        any_codes: set[str] | None = None,
        keep_vocabularies: set[str] | None = None,
        exact_names: set[str] | None = None,
        name_vocabularies: set[str] | None = None,
    ) -> None:
        """Stream CONCEPT.csv once and retain the requested rows."""
        keys = keys or set()
        any_codes = any_codes or set()
        keep_vocabularies = keep_vocabularies or set()
        exact_names = {_norm_name(name) for name in (exact_names or set())}
        name_vocabularies = name_vocabularies or set()
        archive, text, reader, header = _open_tsv(self.zip_path, "CONCEPT.csv")
        expected = [
            "concept_id",
            "concept_name",
            "domain_id",
            "vocabulary_id",
            "concept_class_id",
            "standard_concept",
            "concept_code",
            "valid_start_date",
            "valid_end_date",
            "invalid_reason",
        ]
        if header != expected:
            text.close()
            archive.close()
            raise ValueError(f"Unexpected CONCEPT header: {header}")
        try:
            for row_number, row in enumerate(reader, start=2):
                if row_number % 2_000_000 == 0:
                    print(f"  CONCEPT rows read: {row_number - 1}", flush=True)
                if len(row) != 10:
                    self.malformed_rows["CONCEPT"] += 1
                    continue
                vocabulary_id = row[3]
                self.vocabulary_row_counts[vocabulary_id] += 1
                concept_code = row[6]
                name_key = _norm_name(row[1]) if exact_names else ""
                name_match = (
                    bool(exact_names)
                    and row[5] == "S"
                    and vocabulary_id in name_vocabularies
                    and name_key in exact_names
                )
                wanted = (
                    (vocabulary_id, concept_code) in keys
                    or concept_code in any_codes
                    or vocabulary_id in keep_vocabularies
                    or name_match
                )
                if not wanted:
                    continue
                concept = self._add_concept(row)
                if name_match:
                    self.name_hits.setdefault(name_key, []).append(concept)
        finally:
            text.close()
            archive.close()

    def index_concept_ids(self, concept_ids: set[int]) -> None:
        missing = {concept_id for concept_id in concept_ids if concept_id not in self._by_id}
        if not missing:
            return
        archive, text, reader, header = _open_tsv(self.zip_path, "CONCEPT.csv")
        try:
            for row_number, row in enumerate(reader, start=2):
                if row_number % 2_000_000 == 0:
                    print(f"  CONCEPT id lookup rows read: {row_number - 1}", flush=True)
                if len(row) != 10:
                    self.malformed_rows["CONCEPT"] += 1
                    continue
                concept_id = int(row[0])
                if concept_id not in missing:
                    continue
                self._add_concept(row)
                missing.remove(concept_id)
                if not missing:
                    break
        finally:
            text.close()
            archive.close()
        if missing:
            print(f"  Concept ids absent from CONCEPT.csv: {len(missing)}", flush=True)

    def index_relationships(
        self,
        concept_ids: set[int],
        relationship_ids: set[str] | None = None,
    ) -> None:
        relationship_ids = set(relationship_ids or MAP_RELATIONSHIPS)
        if not concept_ids:
            return
        archive, text, reader, header = _open_tsv(self.zip_path, "CONCEPT_RELATIONSHIP.csv")
        expected = [
            "concept_id_1",
            "concept_id_2",
            "relationship_id",
            "valid_start_date",
            "valid_end_date",
            "invalid_reason",
        ]
        if header != expected:
            text.close()
            archive.close()
            raise ValueError(f"Unexpected CONCEPT_RELATIONSHIP header: {header}")
        try:
            for row_number, row in enumerate(reader, start=2):
                if row_number % 5_000_000 == 0:
                    print(f"  CONCEPT_RELATIONSHIP rows read: {row_number - 1}", flush=True)
                if len(row) != 6:
                    self.malformed_rows["CONCEPT_RELATIONSHIP"] += 1
                    continue
                if row[2] not in relationship_ids:
                    continue
                concept_id_1 = int(row[0])
                if concept_id_1 not in concept_ids:
                    continue
                relationship = ConceptRelationship(
                    concept_id_1=concept_id_1,
                    concept_id_2=int(row[1]),
                    relationship_id=row[2],
                    valid_start_date=row[3],
                    valid_end_date=row[4],
                    invalid_reason=row[5],
                )
                self._relationships.setdefault(concept_id_1, []).append(relationship)
        finally:
            text.close()
            archive.close()

    def index_synonyms(self, concept_ids: set[int], exact_names: set[str] | None = None) -> set[int]:
        """Store synonyms for concept_ids. Return ids whose synonym equals a search name."""
        exact_names = {_norm_name(name) for name in (exact_names or set())}
        matched_ids: set[int] = set()
        archive, text, reader, header = _open_tsv(self.zip_path, "CONCEPT_SYNONYM.csv")
        expected = ["concept_id", "concept_synonym_name", "language_concept_id"]
        if header != expected:
            text.close()
            archive.close()
            raise ValueError(f"Unexpected CONCEPT_SYNONYM header: {header}")
        try:
            for row_number, row in enumerate(reader, start=2):
                if row_number % 2_000_000 == 0:
                    print(f"  CONCEPT_SYNONYM rows read: {row_number - 1}", flush=True)
                if len(row) != 3:
                    self.malformed_rows["CONCEPT_SYNONYM"] += 1
                    continue
                concept_id = int(row[0])
                if concept_id in concept_ids:
                    self._synonyms.setdefault(concept_id, []).append((row[1], row[2]))
                synonym_key = _norm_name(row[1]) if exact_names else ""
                if exact_names and synonym_key in exact_names:
                    matched_ids.add(concept_id)
                    self.synonym_name_hits.setdefault(synonym_key, []).append((concept_id, row[1]))
        finally:
            text.close()
            archive.close()
        return matched_ids

    def concepts_by_code(self, vocabulary_id: str, concept_code: str) -> list[Concept]:
        return list(self._by_vocab_code.get((vocabulary_id, concept_code), []))

    def concepts_by_code_any_vocabulary(self, concept_code: str) -> list[Concept]:
        found = []
        for (vocabulary_id, code), concepts in self._by_vocab_code.items():
            if code == concept_code:
                found.extend(concepts)
        return found

    def concept(self, concept_id: int) -> Concept | None:
        return self._by_id.get(concept_id)

    def relationships_from(self, concept_id: int) -> list[ConceptRelationship]:
        return list(self._relationships.get(concept_id, []))

    def synonyms(self, concept_id: int) -> list[tuple[str, str]]:
        return list(self._synonyms.get(concept_id, []))

    def valid_relationships(self, concept_id: int, relationship_id: str) -> list[ConceptRelationship]:
        return [
            item
            for item in self._relationships.get(concept_id, [])
            if item.relationship_id == relationship_id and item.is_current(self.as_of)
        ]

    def _add_concept(self, row: list[str]) -> Concept:
        concept = Concept(
            concept_id=int(row[0]),
            concept_name=row[1],
            domain_id=row[2],
            vocabulary_id=row[3],
            concept_class_id=row[4],
            standard_concept=row[5],
            concept_code=row[6],
            valid_start_date=row[7],
            valid_end_date=row[8],
            invalid_reason=row[9],
        )
        existing = self._by_id.get(concept.concept_id)
        if existing is None:
            self._by_id[concept.concept_id] = concept
            self._by_vocab_code.setdefault((concept.vocabulary_id, concept.concept_code), []).append(concept)
        return self._by_id[concept.concept_id]


def self_check_validity() -> None:
    """Check active, expired, invalidated, and future-dated concepts and relationships."""

    def concept(**overrides) -> Concept:
        values = dict(
            concept_id=1,
            concept_name="Example",
            domain_id="Condition",
            vocabulary_id="SNOMED",
            concept_class_id="Clinical Finding",
            standard_concept="S",
            concept_code="1",
            valid_start_date="19700101",
            valid_end_date="20991231",
            invalid_reason="",
        )
        values.update(overrides)
        return Concept(**values)

    def relationship(**overrides) -> ConceptRelationship:
        values = dict(
            concept_id_1=1,
            concept_id_2=2,
            relationship_id="Maps to",
            valid_start_date="19700101",
            valid_end_date="20991231",
            invalid_reason="",
        )
        values.update(overrides)
        return ConceptRelationship(**values)

    assert concept().is_current(AS_OF_DATE)
    assert concept().is_standard(AS_OF_DATE)
    assert not concept(valid_end_date="20000101").is_current(AS_OF_DATE)
    assert not concept(invalid_reason="D").is_current(AS_OF_DATE)
    assert not concept(valid_start_date="20990101").is_current(AS_OF_DATE)
    assert not concept(standard_concept="").is_standard(AS_OF_DATE)
    assert relationship().is_current(AS_OF_DATE)
    assert not relationship(valid_end_date="20000101").is_current(AS_OF_DATE)
    assert not relationship(invalid_reason="D").is_current(AS_OF_DATE)
    assert not relationship(valid_start_date="20990101").is_current(AS_OF_DATE)

    store = VocabularyStore(zip_path=Path("unused.zip"), as_of=AS_OF_DATE)
    present = concept(concept_id=2, concept_code="2")
    store._by_id[2] = present
    store._relationships[1] = [
        relationship(concept_id_2=2),
        relationship(concept_id_2=3, valid_end_date="20000101"),
        relationship(concept_id_2=4, invalid_reason="D"),
        relationship(concept_id_2=5, valid_start_date="20990101"),
        relationship(concept_id_2=6),
    ]
    current_targets = [item.concept_id_2 for item in store.valid_relationships(1, "Maps to")]
    assert current_targets == [2, 6]
    assert store.concept(2) is present
    assert store.concept(6) is None
