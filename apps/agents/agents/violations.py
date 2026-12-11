"""A lot's violations, from the API's cache, and which of them a report analyses (D4).

``fetch`` reads ``GET /properties/{bbl}/violation-records`` with the agents' token. The
route reads the API's cache only and never calls Socrata, so it answers offline. The
records come from one snapshot, with each source's as-of date.

``plan`` decides each violation's fate before any model runs:

- A DOB BIS violation that names an ECB violation also in the snapshot is the same
  violation filed twice: only the ECB one is kept.
- Closed violations are listed as not analysed (``closed``). Open ones, and those whose
  status the source cannot tell, are analysed.
- The order is HPD class C, ECB with a balance due, HPD class B, DOB NOW, DOB BIS, ECB
  without a balance, then HPD class A, I or unknown; newest first in each, undated last,
  then by ID.
- Each is routed by the sections it names (``agents.sections``): a section stored in the
  corpus and in force is declared, and the drafter writes about it with no matcher. A
  named section that the corpus holds but has repealed is ``law_not_in_force``. Sections
  named only outside the corpus (the 1968 Building Code, MDL, RCNY) are
  ``law_not_in_corpus``, the detail the first one's family. A violation that names no
  section, or only keys of the corpus's codes that are not stored as such, is searched
  for and matched; with no text to search, it is ``no_text``.
- At most ``max_violations`` go to a model, in that order; the rest are ``cap``.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from agents.models import NotAnalysed, NotAnalysedReason, Source, Violation, ViolationRef
from agents.sections import Family, find_sections

SOURCES: Final[tuple[Source, ...]] = ("dob_bis", "dob_now", "ecb", "hpd")


class ViolationsError(RuntimeError):
    """The API did not give the lot's violations. ``code`` says why, as a code."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


class _Lenient(BaseModel):
    # The API may add fields; the agents read only these.
    model_config = ConfigDict(extra="ignore", frozen=True)


class ViolationRecord(_Lenient):
    source: Source
    violation_id: str
    issued_date: date | None = None
    status: Literal["open", "closed"] | None = None
    description: str | None = None
    violation_type: str | None = None
    violation_class: Literal["A", "B", "C", "I"] | None = None
    balance_due: Decimal | None = None
    law_texts: tuple[str, ...] = ()
    ecb_violation_number: str | None = None

    def snapshot(self) -> Violation:
        return Violation(
            source=self.source,
            violation_id=self.violation_id,
            status=self.status,
            violation_class=self.violation_class,
            violation_type=self.violation_type,
            issued_on=self.issued_date,
            description=self.description,
            law_texts=self.law_texts,
            balance_due=self.balance_due,
        )


class SourceSnapshot(_Lenient):
    source: Source
    as_of: datetime | None = None


class ViolationRecords(_Lenient):
    bbl: str
    sources: tuple[SourceSnapshot, ...]
    records: tuple[ViolationRecord, ...]

    def as_of(self) -> dict[Source, datetime | None]:
        given = {snapshot.source: snapshot.as_of for snapshot in self.sources}
        return {source: given.get(source) for source in SOURCES}


def fetch(http: httpx.Client, bbl: str) -> ViolationRecords:
    """The lot's cached violations. ``http`` carries the API's base URL and the token."""
    try:
        response = http.get(f"/properties/{bbl}/violation-records")
    except httpx.HTTPError as error:
        raise ViolationsError("api_unavailable", type(error).__name__) from error
    if response.status_code == 404:
        raise ViolationsError("lot_not_fetched", "the API has no violations cached for it")
    if response.status_code in (401, 403):
        raise ViolationsError("api_token_refused", f"HTTP {response.status_code}")
    if response.status_code != 200:
        raise ViolationsError("api_unavailable", f"HTTP {response.status_code}")
    try:
        records = ViolationRecords.model_validate_json(response.content)
    except ValidationError as error:
        raise ViolationsError("api_answer_invalid", f"{error.error_count()} problems") from error
    if records.bbl != bbl:
        raise ViolationsError("api_answer_invalid", "another lot's records")
    return records


def api_client(url: str, token: str, *, timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(
        base_url=url,
        headers={"X-Agents-Token": token},
        timeout=httpx.Timeout(timeout, connect=5.0),
        trust_env=False,
    )


class Route(StrEnum):
    DECLARED = "declared"  # a stored section the violation names
    SEARCH = "search"  # names none: search, then the matcher


@dataclass(frozen=True, slots=True)
class Work:
    """A violation a model works on: by the section it names, or by search."""

    violation: Violation
    route: Route
    section: str | None  # the declared section's key

    @property
    def ref(self) -> ViolationRef:
        return self.violation.ref


@dataclass(frozen=True, slots=True)
class Plan:
    inputs: tuple[Violation, ...]
    work: tuple[Work, ...]
    not_analysed: tuple[NotAnalysed, ...]


def _rank(violation: Violation) -> int:
    open_balance = violation.balance_due is not None and violation.balance_due > 0
    match violation.source, violation.violation_class:
        case "hpd", "C":
            return 0
        case "ecb", _ if open_balance:
            return 1
        case "hpd", "B":
            return 2
        case "dob_now", _:
            return 3
        case "dob_bis", _:
            return 4
        case "ecb", _:
            return 5
        case _:
            return 6


def priority(violations: Iterable[Violation]) -> list[Violation]:
    """``violations`` in the order D4 gives them."""
    by_id = sorted(violations, key=lambda v: (v.source, v.violation_id))
    newest = sorted(by_id, key=lambda v: v.issued_on or date.min, reverse=True)
    return sorted(newest, key=lambda v: (_rank(v), v.issued_on is None))


def without_duplicates(records: Sequence[ViolationRecord]) -> list[ViolationRecord]:
    """The records, without a DOB BIS one that names an ECB violation also listed."""
    ecb = {record.violation_id for record in records if record.source == "ecb"}
    return [
        record
        for record in records
        if not (record.source == "dob_bis" and record.ecb_violation_number in ecb)
    ]


def declared_text(violation: Violation) -> str:
    """Where a violation names its sections: its description and ECB's law texts."""
    return "\n".join([violation.description or "", *violation.law_texts]).strip()


def plan(
    records: ViolationRecords,
    stored: Callable[[Sequence[str]], Mapping[str, bool]],
    *,
    max_violations: int,
) -> Plan:
    """Which violations a model works on, and why each other is left out. ``stored``
    gives, for some keys, those in the corpus and whether each is in force."""
    violations = [record.snapshot() for record in without_duplicates(records.records)]
    inputs = priority(violations)
    named = {v.ref: find_sections(declared_text(v)) for v in inputs}
    in_corpus = sorted({r.key for refs in named.values() for r in refs if r.in_corpus})
    status = stored(in_corpus) if in_corpus else {}
    work: list[Work] = []
    left: list[NotAnalysed] = []
    for violation in inputs:
        ref = violation.ref
        if violation.status == "closed":
            left.append(NotAnalysed(violation=ref, reason=NotAnalysedReason.CLOSED))
            continue
        refs = named[ref]
        found = next((r.key for r in refs if status.get(r.key)), None)
        if found is not None:
            item = Work(violation=violation, route=Route.DECLARED, section=found)
        elif any(r.key in status for r in refs):
            left.append(NotAnalysed(violation=ref, reason=NotAnalysedReason.LAW_NOT_IN_FORCE))
            continue
        elif refs and not any(r.in_corpus for r in refs):
            left.append(
                NotAnalysed(
                    violation=ref,
                    reason=NotAnalysedReason.LAW_NOT_IN_CORPUS,
                    detail=refs[0].family.value,
                )
            )
            continue
        elif not declared_text(violation):
            left.append(NotAnalysed(violation=ref, reason=NotAnalysedReason.NO_TEXT))
            continue
        else:
            # It names no section, or one of the corpus's codes that is not stored as
            # such (a parent of stored sections, say): the search's exact step finds
            # what is stored under it.
            item = Work(violation=violation, route=Route.SEARCH, section=None)
        if len(work) >= max_violations:
            left.append(NotAnalysed(violation=ref, reason=NotAnalysedReason.CAP))
        else:
            work.append(item)
    return Plan(inputs=tuple(inputs), work=tuple(work), not_analysed=tuple(left))


# Family codes are the details of law_not_in_corpus: a test holds them to the pattern.
FAMILY_DETAILS: Final = tuple(family.value for family in Family)
