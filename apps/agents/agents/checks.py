"""The Layer-1 checks: what a finding must be before it is written.

Each check raises ``CheckError`` with a ``Refusal`` code, never model text: the code is
what ``run_steps`` records as the reason and what a violation left out carries as its
detail. The flow runs them as a guardrail on each model answer, and retries; the report
store runs them again, on the whole report, before it writes (``gate``). The database
holds the last line (migration 0013).

1. ``cited_section``: the section is in ``code_sections`` under exactly that key, and in
   force. There is no fallback to a parent section.
2. ``own_violation``: the finding is for the violation being worked on, which the
   report's snapshot holds. The code sets it, never a model.
3. ``candidate``: the matcher chose one of the candidates it was given.
4. ``drafted_section``: the drafter's section is the one the route or the matcher gave.
5. ``quote``: the evidence is a verbatim run of at least ``MIN_EVIDENCE_WORDS`` words of
   the cited text, normalised (NFKC, one kind of dash and quote, whitespace collapsed);
   what is kept is the section's own text, and its page is where the run starts.
6. ``references``: every section the corrective action names is a key in the corpus or
   one the cited section itself names.
7. ``required``: no required field is empty.
8. ``structured``: the crew gave a structured answer (``result.pydantic`` is not None).
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Final, Protocol

from pydantic import BaseModel
from sqlalchemy import Connection, text

from agents.models import Citation, Finding, ReportDraft, ViolationRef
from agents.sections import canonical_key, find_sections

MIN_EVIDENCE_WORDS: Final = 8

_SECTIONS: Final = text(
    """
    SELECT s.section_key, s.title, s.text, s.page_start, s.page_breaks,
           d.edition, d.url, d.as_of,
           EXISTS (SELECT 1 FROM code_chunks AS c WHERE c.section = s.section_key) AS in_force
    FROM code_sections AS s JOIN corpus_documents AS d ON d.id = s.document_id
    WHERE s.section_key = ANY(:keys)
    """
)
_KNOWN: Final = text("SELECT section_key FROM code_sections WHERE section_key = ANY(:keys)")

# Read as one: the dashes and quotes a model or a PDF may swap for one another.
_SAME: Final = str.maketrans(
    {
        **dict.fromkeys(
            map(
                ord,
                "\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{FIGURE DASH}\N{EN DASH}\N{EM DASH}"
                "\N{HORIZONTAL BAR}\N{MINUS SIGN}",
            ),
            "-",
        ),
        **dict.fromkeys(
            map(
                ord,
                "\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}"
                "\N{SINGLE LOW-9 QUOTATION MARK}\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}"
                "\N{PRIME}",
            ),
            "'",
        ),
        **dict.fromkeys(
            map(
                ord,
                "\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}"
                "\N{DOUBLE LOW-9 QUOTATION MARK}\N{DOUBLE HIGH-REVERSED-9 QUOTATION MARK}"
                "\N{DOUBLE PRIME}",
            ),
            '"',
        ),
    }
)
_WHITESPACE: Final = re.compile(r"\s+")


class Refusal(StrEnum):
    """Why a check refused: a code."""

    SECTION_NOT_IN_CORPUS = "section_not_in_corpus"
    SECTION_NOT_IN_FORCE = "section_not_in_force"
    WRONG_VIOLATION = "wrong_violation"
    NOT_A_CANDIDATE = "not_a_candidate"
    WRONG_SECTION = "wrong_section"
    EVIDENCE_TOO_SHORT = "evidence_too_short"
    EVIDENCE_NOT_VERBATIM = "evidence_not_verbatim"
    WRONG_PAGE = "wrong_page"
    CITATION_CHANGED = "citation_changed"
    UNKNOWN_REFERENCE = "unknown_reference"
    EMPTY_FIELD = "empty_field"
    NO_STRUCTURED_OUTPUT = "no_structured_output"


class CheckError(ValueError):
    """A check refused. ``refusal`` says which, as a code."""

    def __init__(self, refusal: Refusal) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal


@dataclass(frozen=True, slots=True)
class StoredSection:
    """A section as ``code_sections`` holds it, with its document's citation."""

    key: str
    title: str
    text: str
    page_start: int
    page_breaks: tuple[int, ...]
    edition: str
    url: str
    as_of: date
    in_force: bool

    def page_at(self, offset: int) -> int:
        """The page of the character at ``offset`` in ``text``."""
        return self.page_start + sum(1 for b in self.page_breaks if b <= offset)


@dataclass(frozen=True, slots=True)
class Quote:
    """The evidence as the section's own text: where it starts and on which page."""

    text: str
    start: int
    page: int


class _Result(Protocol):
    @property
    def pydantic(self) -> BaseModel | None: ...


def read_sections(connection: Connection, keys: Iterable[str]) -> dict[str, StoredSection]:
    """The sections stored under exactly ``keys``."""
    rows = connection.execute(_SECTIONS, {"keys": sorted(set(keys))})
    return {
        row.section_key: StoredSection(
            key=row.section_key,
            title=row.title,
            text=row.text,
            page_start=row.page_start,
            page_breaks=tuple(row.page_breaks),
            edition=row.edition,
            url=row.url,
            as_of=row.as_of,
            in_force=bool(row.in_force),
        )
        for row in rows
    }


def known_keys(connection: Connection) -> Callable[[Iterable[str]], set[str]]:
    """Which of some keys are in ``code_sections``, read on demand."""

    def known(keys: Iterable[str]) -> set[str]:
        return set(connection.execute(_KNOWN, {"keys": sorted(set(keys))}).scalars())

    return known


# 1


def cited_section(key: str, sections: Mapping[str, StoredSection]) -> StoredSection:
    """The section stored under exactly ``key``, in force."""
    section = sections.get(key)
    if section is None:
        raise CheckError(Refusal.SECTION_NOT_IN_CORPUS)
    if not section.in_force:
        raise CheckError(Refusal.SECTION_NOT_IN_FORCE)
    return section


# 2


def own_violation(
    ref: ViolationRef, current: ViolationRef, snapshot: Iterable[ViolationRef]
) -> None:
    """``ref`` is the violation being worked on, and the snapshot holds it."""
    if ref != current or ref not in set(snapshot):
        raise CheckError(Refusal.WRONG_VIOLATION)


# 3


def candidate(answer: str | None, candidates: Sequence[str]) -> str | None:
    """The candidate key the matcher chose, or None if it chose none. The answer may write
    the key another way ("28-301.1", "§ 28-301.1"); it must name one candidate."""
    if answer is None:
        return None
    key = answer if answer in candidates else canonical_key(answer)
    if key is None or key not in candidates:
        raise CheckError(Refusal.NOT_A_CANDIDATE)
    return key


# 4


def drafted_section(key: str, routed: str) -> None:
    """The drafter's section is the one the route or the matcher gave it."""
    if key != routed:
        raise CheckError(Refusal.WRONG_SECTION)


# 5


def _normalised(text: str) -> tuple[str, list[int]]:
    """``text`` normalised, and for each of its characters the offset in ``text`` it came
    from. Whitespace runs become one space; leading and trailing whitespace goes."""
    out: list[str] = []
    origin: list[int] = []
    for offset, char in enumerate(text):
        if char.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                origin.append(offset)
            continue
        for piece in unicodedata.normalize("NFKC", char).translate(_SAME):
            if piece.isspace():
                if out and out[-1] != " ":
                    out.append(" ")
                    origin.append(offset)
                continue
            out.append(piece)
            origin.append(offset)
    if out and out[-1] == " ":
        out.pop()
        origin.pop()
    return "".join(out), origin


def quote(evidence: str, section: StoredSection) -> Quote:
    """``evidence`` found in the section's text: the section's own words and their page."""
    wanted, _ = _normalised(evidence)
    if len(wanted.split()) < MIN_EVIDENCE_WORDS:
        raise CheckError(Refusal.EVIDENCE_TOO_SHORT)
    haystack, origin = _normalised(section.text)
    at = haystack.find(wanted)
    if at < 0:
        raise CheckError(Refusal.EVIDENCE_NOT_VERBATIM)
    # Whole characters of the text: a run may start or end inside what NFKC made of one.
    start = origin[at]
    end = origin[at + len(wanted) - 1] + 1
    words = section.text[start:end]
    if len(words.split()) < MIN_EVIDENCE_WORDS:
        raise CheckError(Refusal.EVIDENCE_TOO_SHORT)
    return Quote(text=words, start=start, page=section.page_at(start))


# 6


def references(
    action: str, section: StoredSection, known: Callable[[Iterable[str]], set[str]]
) -> None:
    """Every section ``action`` names is in the corpus or named by the cited section."""
    named = {ref.key for ref in find_sections(action)}
    if not named:
        return
    allowed = {section.key} | {ref.key for ref in find_sections(section.text)}
    rest = named - allowed
    if rest and rest - known(rest):
        raise CheckError(Refusal.UNKNOWN_REFERENCE)


# 7


def required(**fields: str | None) -> None:
    """None of ``fields`` is missing or blank."""
    if any(value is None or not value.strip() for value in fields.values()):
        raise CheckError(Refusal.EMPTY_FIELD)


# 8


def structured[T: BaseModel](result: _Result | None, model: type[T]) -> T:
    """The crew's structured answer, of ``model``'s type."""
    answer = None if result is None else result.pydantic
    if not isinstance(answer, model):
        raise CheckError(Refusal.NO_STRUCTURED_OUTPUT)
    return answer


def citation(section: StoredSection, evidence: Quote) -> Citation:
    """The citation of ``section`` at ``evidence``, as a report keeps it."""
    return Citation(
        code_section=section.key,
        section_title=section.title,
        section_text=section.text,
        edition=section.edition,
        page=evidence.page,
        source_url=section.url,
        source_as_of=section.as_of,
    )


def check_finding(
    finding: Finding,
    sections: Mapping[str, StoredSection],
    known: Callable[[Iterable[str]], set[str]],
) -> None:
    """Checks 1, 5, 6 and 7 on a finding as it will be written, against the corpus now."""
    required(
        evidence=finding.evidence,
        corrective_action=finding.corrective_action,
        section_title=finding.citation.section_title,
        edition=finding.citation.edition,
    )
    section = cited_section(finding.citation.code_section, sections)
    if citation(section, Quote(text="", start=0, page=finding.citation.page)) != finding.citation:
        raise CheckError(Refusal.CITATION_CHANGED)
    found = quote(finding.evidence, section)
    if found.text != finding.evidence:
        raise CheckError(Refusal.EVIDENCE_NOT_VERBATIM)
    if found.page != finding.citation.page:
        raise CheckError(Refusal.WRONG_PAGE)
    references(finding.corrective_action, section, known)


def gate(
    report: ReportDraft,
    sections: Mapping[str, StoredSection],
    known: Callable[[Iterable[str]], set[str]],
) -> list[tuple[ViolationRef, Refusal]]:
    """What the store refuses to write: each finding's violation and why. Check 2 holds
    for the report as a whole: its findings are for its own inputs (ReportDraft)."""
    refused: list[tuple[ViolationRef, Refusal]] = []
    snapshot = [violation.ref for violation in report.inputs]
    for finding in report.findings:
        try:
            own_violation(finding.violation, finding.violation, snapshot)
            check_finding(finding, sections, known)
        except CheckError as error:
            refused.append((finding.violation, error.refusal))
    return refused
