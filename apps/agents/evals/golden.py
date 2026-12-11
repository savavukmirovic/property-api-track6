"""The retrieval golden set: its schema, its guards, and the rule that picks its
violation-text questions (docs/track6/golden-protocols.md).

evals/golden/retrieval.jsonl holds one question per line, of three kinds:

- violation_text: a recorded violation's own text, with the citation that declares its
  section removed. The rule in ``violation_text_queries`` picks them from the rows in
  evals/golden/rows, so none is chosen by hand, and a test checks the file against it.
- number_variant: one section's number as people write it. Some forms the parser reads,
  some it does not.
- paraphrase: written by hand from a recorded violation's text, not from the section,
  and reviewed by a person.

A question's expected keys are the sections in the corpus that its violation's record
declares, in its text or in ECB's law texts. Any of them, or a descendant, is a hit.

Importing this module imports ``agents``, which installs the local-only guard.
"""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agents.sections import CORPUS_KEY_PATTERN, find_sections, normalise

GOLDEN_DIR: Final = Path(__file__).parent / "golden"
ROWS_DIR: Final = GOLDEN_DIR / "rows"
RETRIEVAL: Final = GOLDEN_DIR / "retrieval.jsonl"

MIN_GROUP: Final = 4  # violations that must declare a key set before it gives a question
MIN_WORDS: Final = 5  # a violation text shorter than this, once its citation is removed, is skipped
LEAK_RUN: Final = 8  # shared consecutive words that make a question a copy of its source


class QueryKind(StrEnum):
    VIOLATION_TEXT = "violation_text"
    NUMBER_VARIANT = "number_variant"
    PARAPHRASE = "paraphrase"


_ID_PREFIX: Final = {
    QueryKind.VIOLATION_TEXT: "vt",
    QueryKind.NUMBER_VARIANT: "nv",
    QueryKind.PARAPHRASE: "pp",
}


class Source(StrEnum):
    """The system a violation was issued in, as the API's ViolationSource names it."""

    DOB_BIS = "dob_bis"
    DOB_NOW = "dob_now"
    ECB = "ecb"
    HPD = "hpd"


# The field the API serves as a violation's description, and its ID, per source.
TEXT_FIELDS: Final = {
    Source.DOB_BIS: "description",
    Source.DOB_NOW: "violation_remarks",
    Source.ECB: "violation_description",
    Source.HPD: "novdescription",
}
ID_FIELDS: Final = {
    Source.DOB_BIS: "number",
    Source.DOB_NOW: "violation_number",
    Source.ECB: "ecb_violation_number",
    Source.HPD: "violationid",
}
_LAW_FIELD = re.compile(r"section_law_description([0-9]+)")
_CORPUS_KEY = re.compile(CORPUS_KEY_PATTERN)


class ViolationRef(BaseModel):
    """A recorded violation: a violation ID is unique only within its source."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bbl: str = Field(pattern=r"^[1-5][0-9]{9}$")
    source: Source
    id: str = Field(min_length=1)


class RetrievalQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^(vt|nv|pp)-[0-9]{2}$")
    kind: QueryKind
    query: str = Field(min_length=1)
    expected: tuple[str, ...] = Field(min_length=1)
    violation: ViolationRef | None = None  # where a violation text or a paraphrase comes from

    @field_validator("query")
    @classmethod
    def _squeezed(cls, query: str) -> str:
        if query != " ".join(query.split()):
            msg = "a question is trimmed, with single spaces"
            raise ValueError(msg)
        return query

    @field_validator("expected")
    @classmethod
    def _corpus_keys(cls, keys: tuple[str, ...]) -> tuple[str, ...]:
        outside = [key for key in keys if not _CORPUS_KEY.fullmatch(key)]
        if outside:
            msg = f"not a key in the corpus: {', '.join(outside)}"
            raise ValueError(msg)
        if list(keys) != sorted(set(keys)):
            msg = "expected keys are distinct and sorted"
            raise ValueError(msg)
        return keys

    @model_validator(mode="after")
    def _kind_rules(self) -> Self:
        if not self.id.startswith(f"{_ID_PREFIX[self.kind]}-"):
            msg = f"a {self.kind} question's ID starts with {_ID_PREFIX[self.kind]}-"
            raise ValueError(msg)
        if self.kind is QueryKind.NUMBER_VARIANT:
            if self.violation is not None or len(self.expected) != 1:
                msg = "a number variant names one key and comes from no violation"
                raise ValueError(msg)
        elif self.violation is None:
            msg = f"a {self.kind} question names the violation it comes from"
            raise ValueError(msg)
        return self


def load_retrieval(path: Path = RETRIEVAL) -> list[RetrievalQuery]:
    """Every question in the set, in file order. A blank line is an error."""
    queries = [RetrievalQuery.model_validate_json(line) for line in path.read_text().splitlines()]
    ids = [query.id for query in queries]
    if len(set(ids)) != len(ids):
        msg = "question IDs repeat"
        raise ValueError(msg)
    return queries


def dump_line(query: RetrievalQuery) -> str:
    """A question as one line of retrieval.jsonl. A character outside ASCII is escaped, but
    "§", so that a dash or a space from another system shows in review."""
    line = json.dumps(query.model_dump(mode="json"), ensure_ascii=False)
    return "".join(c if c.isascii() or c == "§" else json.dumps(c)[1:-1] for c in line)


# Guards

_WORD = re.compile(r"[0-9a-z]+")


def words(text: str) -> list[str]:
    """A text's words after NFKC and casefolding: runs of letters and digits."""
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def shared_run(left: str, right: str) -> int:
    """The longest run of consecutive words two texts share."""
    a, b = words(left), words(right)
    best = 0
    previous = [0] * (len(b) + 1)
    for word in a:
        current = [0] * (len(b) + 1)
        for j, other in enumerate(b, start=1):
            if word == other:
                current[j] = previous[j - 1] + 1
                best = max(best, current[j])
        previous = current
    return best


def names_number(text: str, key: str) -> bool:
    """Whether ``text`` writes ``key``'s section number in any form: "27-2005",
    "27 2005", "272005", or the section alone, "2005". Subsections need not follow."""
    title, _, section = key.removeprefix("AC ").partition("-")
    number = section.split(".")[0]
    pattern = rf"(?<![0-9]){title}[^0-9A-Z]*{number}(?![0-9])|(?<![0-9.]){number}(?![0-9])"
    return re.search(pattern, normalise(text)) is not None


def leaks(query: str, expected: Iterable[str]) -> bool:
    """Whether a violation text or a paraphrase gives its answer away: it names a section
    the parser reads, or writes an expected section's number."""
    return bool(find_sections(query)) or any(names_number(query, key) for key in expected)


# The recorded rows


@dataclass(frozen=True, slots=True)
class RecordedViolation:
    ref: ViolationRef
    text: str  # whitespace squeezed, as the API serves a description
    law_texts: tuple[str, ...]  # ECB's, trimmed, in field order

    @property
    def expected(self) -> tuple[str, ...]:
        """The sections in the corpus its record declares."""
        found = (ref for text in (self.text, *self.law_texts) for ref in find_sections(text))
        return tuple(sorted({ref.key for ref in found if ref.in_corpus}))


def recorded_violations(rows_dir: Path = ROWS_DIR) -> Iterator[RecordedViolation]:
    """Every recorded row, lot by lot, source by source, in recorded order."""
    for path in sorted(rows_dir.glob("*.json")):
        lot = json.loads(path.read_text())
        for name, rows in lot["rows"].items():
            source = Source(name)
            for row in rows:
                laws = sorted(
                    (int(found[1]), value.strip())
                    for field, value in row.items()
                    if (found := _LAW_FIELD.fullmatch(field)) and value and value.strip()
                )
                yield RecordedViolation(
                    ViolationRef(bbl=lot["bbl"], source=source, id=row[ID_FIELDS[source]]),
                    " ".join((row.get(TEXT_FIELDS[source]) or "").split()),
                    tuple(text for _, text in laws),
                )


# Violation-text questions

# Words that belong to a citation: a code's name, a section mark, a joining word. With
# numbers, subdivisions and punctuation, a citation is made of nothing else.
_NAME = (
    r"ADM(?:IN(?:ISTRATIVE)?)?\.?|AD\.|CODE|HMC|H\.M\.C\.|BC|B\.C\.|MDL|M\.D\.L\.|M/D|LAW"
    r"|RCNY|R\.C\.N\.Y\.|§+|SECS?\.?|SECTIONS?|AND|&"
)
_PUNCTUATION = r"[:;,.\-()]*"
_CITATION_WORD = re.compile(
    rf"(?:{_NAME}|[§(]*[A-Z]?[0-9][0-9A-Z.\-()&;,]*|(?:\(?[0-9A-Z&]{{1,6}}\))+)?{_PUNCTUATION}"
)
_NAME_WORD = re.compile(rf"(?:{_NAME})?{_PUNCTUATION}")
# Words that introduce a citation at a text's end: "AS PER AD. CODE SEC. 28-309.4".
_INTRODUCING = frozenset({"AS", "PER", "OF", "BY", "UNDER", "PURSUANT", "TO"})


def _keys(pieces: Sequence[str]) -> frozenset[str]:
    return frozenset(ref.key for ref in find_sections(" ".join(pieces)))


def without_citation(text: str) -> str | None:
    """``text`` with its citation removed, when the citation opens or closes it and is all
    the text names: "§ 27-2005 ADM CODE REPAIR THE ..." gives "REPAIR THE ...", and
    "... OF ENERGY USE AS PER AD. CODE SEC. 28-309.4" gives "... OF ENERGY USE". A text
    that names no section is returned whole; one that names a section anywhere else, or
    nothing but its citation, gives None."""
    named = _keys([text])
    if not named:
        return text
    split = text.split()
    head = next(
        (n for n in range(1, len(split)) if _keys(split[:n]) == named and not _keys(split[n:])),
        None,
    )
    if head is not None:
        while head < len(split) and _NAME_WORD.fullmatch(split[head]):
            head += 1
        if all(_CITATION_WORD.fullmatch(word) for word in split[:head]):
            return " ".join(split[head:]) or None
    tail = next(
        (
            n
            for n in range(len(split) - 1, 0, -1)
            if _keys(split[n:]) == named and not _keys(split[:n])
        ),
        None,
    )
    if tail is not None:
        while tail > 0 and (
            _NAME_WORD.fullmatch(split[tail - 1]) or split[tail - 1] in _INTRODUCING
        ):
            tail -= 1
        if all(_CITATION_WORD.fullmatch(word) or word in _INTRODUCING for word in split[tail:]):
            return " ".join(split[:tail]) or None
    return None


def _order(ref: ViolationRef) -> str:
    """A fixed order that favours no lot, source or text."""
    return hashlib.sha256(f"{ref.bbl}/{ref.source}/{ref.id}".encode()).hexdigest()


def violation_text_queries(violations: Iterable[RecordedViolation]) -> list[RetrievalQuery]:
    """The violation-text questions, by this rule:

    1. A recorded violation qualifies when its record declares a section in the corpus,
       its text without its citation has at least MIN_WORDS words, and that text gives
       nothing away (``leaks``).
    2. Qualifying violations are grouped by their expected keys. Every group of at least
       MIN_GROUP violations gives one question, the largest group first, ties by keys.
    3. A group's question comes from its violation first in sha256 order of
       "bbl/source/id", skipping a text another group already gave.
    """
    groups: dict[tuple[str, ...], list[tuple[str, RecordedViolation, str]]] = defaultdict(list)
    for violation in violations:
        expected = violation.expected
        query = without_citation(violation.text) if expected else None
        if query and len(query.split()) >= MIN_WORDS and not leaks(query, expected):
            groups[expected].append((_order(violation.ref), violation, query))
    ranked = sorted(groups.items(), key=lambda group: (-len(group[1]), group[0]))
    chosen: list[RetrievalQuery] = []
    used: set[str] = set()
    for expected, members in ranked:
        if len(members) < MIN_GROUP:
            break
        for _, violation, query in sorted(members, key=lambda member: member[0]):
            if query not in used:
                used.add(query)
                chosen.append(
                    RetrievalQuery(
                        id=f"vt-{len(chosen) + 1:02d}",
                        kind=QueryKind.VIOLATION_TEXT,
                        query=query,
                        expected=expected,
                        violation=violation.ref,
                    )
                )
                break
    return chosen


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Print the violation-text questions the rule picks from the recorded rows."
    )
    parser.parse_args(argv)
    for query in violation_text_queries(recorded_violations()):
        print(dump_line(query))


if __name__ == "__main__":
    main()
