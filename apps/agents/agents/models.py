"""What the models answer and what a report holds, as Pydantic models.

A model writes three things only:

- ``SectionMatch``: the matcher's choice among the candidates it was given, or none;
- ``ActionDraft``: the drafter's verbatim evidence and its corrective action;
- ``JudgeAnswer``: the judge's advice on a finding, as criteria codes (R1 to R4) only.

Everything else in a report is the code's: which violation a finding is for
(``ViolationRef``), the section the drafter was given, and the citation: title, text,
page, edition, URL and as-of date (``Citation``), and the confidence.

``ReportDraft`` is what the worker writes for one run (agents/report_store.py). Its
inputs are the violations it was given; each is either a finding or not analysed, with
a reason from ``NotAnalysedReason`` and a detail that is a code, never model text. The
database holds the same rules (migration 0013); the models refuse first, with a clearer
message.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from agents.sections import CORPUS_KEY_PATTERN

# A reason, error or step code: what the database calls a code (migration 0013).
CODE_PATTERN: Final = r"^[a-z][a-z0-9_]*$"
BBL_PATTERN: Final = r"^[1-5][0-9]{9}$"
MODEL_PATTERN: Final = r"^ollama/[^@\s]+@sha256:[0-9a-f]{64}$"
CRITERIA: Final = ("R1", "R2", "R3", "R4")

Criterion = Literal["R1", "R2", "R3", "R4"]

Code = Annotated[str, StringConstraints(pattern=CODE_PATTERN)]
SectionKey = Annotated[str, StringConstraints(pattern=rf"^{CORPUS_KEY_PATTERN}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1)]
Source = Literal["dob_bis", "dob_now", "ecb", "hpd"]

_BLANK: Final = re.compile(r"^\s*$")


class NotAnalysedReason(StrEnum):
    """Why a violation in a report has no finding. The database lists the same."""

    CLOSED = "closed"
    CAP = "cap"
    BUDGET = "budget"
    LAW_NOT_IN_CORPUS = "law_not_in_corpus"
    LAW_NOT_IN_FORCE = "law_not_in_force"
    NO_MATCH = "no_match"
    NO_TEXT = "no_text"
    GUARDRAIL_FAILED = "guardrail_failed"
    SOURCE_NEVER_FETCHED = "source_never_fetched"


class MatchMethod(StrEnum):
    """How a finding's section was found: the violation names it, or the matcher chose it
    from the search's candidates."""

    DECLARED = "declared"
    AGENT = "agent"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _not_blank(value: str, name: str) -> str:
    if _BLANK.match(value):
        raise ValueError(f"{name} is blank")
    return value


class SectionMatch(_Strict):
    """The matcher's answer: one of the candidate keys it was given, or null for none."""

    code_section: str | None = Field(
        description="The key of the one candidate section the violation breaks, exactly as"
        " listed, or null if none of them does."
    )


class ActionDraft(_Strict):
    """The drafter's answer for the section it was given."""

    evidence: str = Field(
        description="At least eight consecutive words copied exactly from the section text"
        " that show what the section requires."
    )
    corrective_action: str = Field(
        description="What the owner must do to comply, within what the section requires."
    )


class JudgeAnswer(_Strict):
    """The judge's answer on one finding: the rubric's criteria it fails, if any."""

    concerns: list[Criterion] = Field(
        description="The criteria (R1, R2, R3, R4) this finding fails, each at most once;"
        " an empty list if it meets all four."
    )


class NotJudgedReason(StrEnum):
    """Why the judge gave no advice on a finding. The database lists the same (0015)."""

    JUDGE_UNAVAILABLE = "judge_unavailable"
    GUARDRAIL_FAILED = "guardrail_failed"
    BUDGET = "budget"


class ViolationRef(_Strict):
    """A violation: its ID is unique only within its source."""

    source: Source
    violation_id: Annotated[str, StringConstraints(min_length=1)]

    def __str__(self) -> str:
        return f"{self.source}:{self.violation_id}"


class Violation(_Strict):
    """A violation as the report keeps it: its own snapshot of the API's record."""

    source: Source
    violation_id: Annotated[str, StringConstraints(min_length=1)]
    status: Literal["open", "closed"] | None = None
    violation_class: Literal["A", "B", "C", "I"] | None = None
    violation_type: str | None = None
    issued_on: date | None = None
    description: str | None = None
    law_texts: tuple[str, ...] = ()
    balance_due: Decimal | None = None

    @property
    def ref(self) -> ViolationRef:
        return ViolationRef(source=self.source, violation_id=self.violation_id)


class Citation(_Strict):
    """The cited section as the report keeps it, from the corpus at the time."""

    code_section: SectionKey
    section_title: Text
    section_text: Text
    edition: Text
    page: Annotated[int, Field(ge=1)]
    source_url: Annotated[str, StringConstraints(pattern=r"^https://[^/?#\s]+([/?#]\S*)?$")]
    source_as_of: date


class Finding(_Strict):
    """A violation, the section it breaks and what to do about it."""

    violation: ViolationRef
    citation: Citation
    evidence: Text
    corrective_action: Text
    confidence: Annotated[float, Field(ge=0, le=1)]
    match_method: MatchMethod

    @model_validator(mode="after")
    def _check(self) -> Self:
        _not_blank(self.evidence, "evidence")
        _not_blank(self.corrective_action, "corrective_action")
        if self.match_method is MatchMethod.DECLARED and self.confidence != 1:
            raise ValueError("a declared section is certain: confidence 1")
        return self


class NotAnalysed(_Strict):
    """A violation without a finding, and why, in codes."""

    violation: ViolationRef
    reason: NotAnalysedReason
    detail: Code | None = None


class FindingJudgement(_Strict):
    """The judge's advice on the finding for ``violation``: the criteria it fails, or why
    it gave none. Advice for the reviewer only: it changes nothing in the finding."""

    violation: ViolationRef
    concerns: tuple[Criterion, ...] = ()
    not_judged: NotJudgedReason | None = None
    model: Annotated[str, StringConstraints(pattern=MODEL_PATTERN)]
    judge_version: Annotated[str, StringConstraints(min_length=1)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if len(set(self.concerns)) != len(self.concerns):
            raise ValueError("a criterion is named twice")
        if self.not_judged is not None and self.concerns:
            raise ValueError("a finding the judge did not judge has no concerns")
        return self


class ReportDraft(_Strict):
    """What one run writes: its inputs, each a finding or not analysed."""

    run_id: Annotated[int, Field(ge=1)]
    bbl: Annotated[str, StringConstraints(pattern=BBL_PATTERN)]
    model: Annotated[str, StringConstraints(pattern=MODEL_PATTERN)]
    rubric_version: Annotated[str, StringConstraints(min_length=1)]
    seed: int
    violations_as_of: dict[Source, datetime | None]
    corpus_version: Annotated[int, Field(ge=1)]
    supersedes_report_id: int | None = None
    inputs: tuple[Violation, ...]
    findings: tuple[Finding, ...] = ()
    not_analysed: tuple[NotAnalysed, ...] = ()
    # The judge's advice, at most one per finding; none when the judge is off.
    judgements: tuple[FindingJudgement, ...] = ()

    @model_validator(mode="after")
    def _judgements_are_of_findings(self) -> Self:
        judged = [judgement.violation for judgement in self.judgements]
        if len(set(judged)) != len(judged):
            raise ValueError("a finding is judged twice")
        if not set(judged) <= {finding.violation for finding in self.findings}:
            raise ValueError("a judgement is not of one of the report's findings")
        return self

    @model_validator(mode="after")
    def _inputs_are_findings_and_not_analysed(self) -> Self:
        if not self.inputs:
            raise ValueError("a report has inputs")
        inputs = [violation.ref for violation in self.inputs]
        if len(set(inputs)) != len(inputs):
            raise ValueError("an input is listed twice")
        found = [finding.violation for finding in self.findings]
        left = [entry.violation for entry in self.not_analysed]
        if len(set(found) | set(left)) != len(found) + len(left):
            raise ValueError("a violation is both a finding and not analysed, or one twice")
        if set(found) | set(left) != set(inputs):
            raise ValueError("inputs must be the findings and the violations not analysed")
        return self
