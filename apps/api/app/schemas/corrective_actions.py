"""Corrective-action reports, as the API serves them (Track 6, D9).

Two answers for a lot:

- ``CorrectiveActionsPublic``, for anyone (anonymous, viewer, the print page): the last
  approved report with its accepted findings only, what it covers, how it was made and
  whether it is still current. No reviewer's subject or comment, no rejected finding or
  reason, no run, worker or error.
- ``CorrectiveActionsReviewer``, for a signed-in reviewer through the BFF: the same, and
  the working report (the newest, whatever its state) with every finding and the text of
  each cited section, the judge's advice on each finding, the last run and the worker's
  state.

Model text (evidence, corrective action) is plain text: clients show it as such, never as
markdown or links.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.canary import CANARY_BBL
from app.schemas.property import Bbl, ViolationStatus
from app.schemas.violation_records import ViolationSource

MAX_COMMENT = 2000


class Criterion(StrEnum):
    """The rubric's criteria (docs/track6/rubric-v1.md): R1 the section applies to the
    violation; R2 the evidence is a verbatim quote that supports R1; R3 the action is
    concrete and within what the section requires; R4 no claim goes beyond the section."""

    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"


class MatchMethod(StrEnum):
    """declared: the violation names the section. agent: the search and the matcher
    model chose it among the candidates."""

    DECLARED = "declared"
    AGENT = "agent"


MATCH_METHOD_TEXT: dict[MatchMethod, str] = {
    MatchMethod.DECLARED: "The violation names this section.",
    MatchMethod.AGENT: "The violation names no section; a search and the model chose this one.",
}


class JudgeOutcome(StrEnum):
    """judged: the judge named the criteria it thinks the finding fails (maybe none).
    not_judged: it gave no advice, for ``reason``."""

    JUDGED = "judged"
    NOT_JUDGED = "not_judged"


class NotJudgedReason(StrEnum):
    """Why the judge gave no advice on a finding."""

    JUDGE_UNAVAILABLE = "judge_unavailable"
    GUARDRAIL_FAILED = "guardrail_failed"
    BUDGET = "budget"


NOT_JUDGED_TEXT: dict[NotJudgedReason, str] = {
    NotJudgedReason.JUDGE_UNAVAILABLE: "The judge model was not available.",
    NotJudgedReason.GUARDRAIL_FAILED: "The judge gave no answer in the expected form.",
    NotJudgedReason.BUDGET: "The judge ran out of time before this finding.",
}


class NotAnalysedReason(StrEnum):
    """Why a violation has no finding. Each has a sentence for people (``text``)."""

    CLOSED = "closed"
    CAP = "cap"
    BUDGET = "budget"
    LAW_NOT_IN_CORPUS = "law_not_in_corpus"
    LAW_NOT_IN_FORCE = "law_not_in_force"
    NO_MATCH = "no_match"
    NO_TEXT = "no_text"
    GUARDRAIL_FAILED = "guardrail_failed"
    SOURCE_NEVER_FETCHED = "source_never_fetched"


NOT_ANALYSED_TEXT: dict[NotAnalysedReason, str] = {
    NotAnalysedReason.CLOSED: "Closed at the source.",
    NotAnalysedReason.CAP: "Over the report's limit of violations; lower priority.",
    NotAnalysedReason.BUDGET: "The report's time ran out before this violation.",
    NotAnalysedReason.LAW_NOT_IN_CORPUS: "Cites a law this system does not hold "
    "(for example the 1968 Building Code).",
    NotAnalysedReason.LAW_NOT_IN_FORCE: "Cites a section that has been repealed.",
    NotAnalysedReason.NO_MATCH: "No section of the code could be matched with confidence.",
    NotAnalysedReason.NO_TEXT: "The source gives no description to work from.",
    NotAnalysedReason.GUARDRAIL_FAILED: "The model's answers failed the checks; left out "
    "rather than guessed.",
    NotAnalysedReason.SOURCE_NEVER_FETCHED: "Its source was never fetched for this property.",
}


class ReportDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class FindingDecision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ReviewState(StrEnum):
    """awaiting_review: no decision yet. approved: published. rejected: never published;
    ask for a new draft."""

    AWAITING_REVIEW = "awaiting_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class WorkerState(StrEnum):
    READY = "ready"
    BUSY = "busy"
    SETUP_INCOMPLETE = "setup_incomplete"


class FreshnessVerdict(StrEnum):
    CURRENT = "current"
    STALE = "stale"


class FreshnessReason(StrEnum):
    """new_violations: an open violation the report does not cover. violations_closed: a
    violation with a finding has closed or left the source since. corpus_changed: the
    code corpus has a newer version. rubric_changed: reports are now written under
    another rubric or prompts."""

    NEW_VIOLATIONS = "new_violations"
    VIOLATIONS_CLOSED = "violations_closed"
    CORPUS_CHANGED = "corpus_changed"
    RUBRIC_CHANGED = "rubric_changed"


class ReportViolation(BaseModel):
    source: ViolationSource = Field(description="The system the violation was issued in.")
    id: str = Field(description="Its ID in that source; unique only together with source.")
    status: ViolationStatus | None = Field(description="As the report saw it; null: unknown.")
    violation_class: str | None = Field(description="HPD's hazard class, else null.")
    issued_on: date | None = Field(description="Issue date; null when the source has none.")
    description: str | None = Field(description="The source's description, as it was.")


class PublishedFinding(BaseModel):
    id: int
    violation: ReportViolation
    code_section: str = Field(description="The cited section's key.", examples=["AC 28-301.1"])
    section_title: str
    edition: str = Field(description="The edition of the code the section is from.")
    page: int = Field(ge=1, description="The PDF page the evidence starts on.")
    evidence: str = Field(description="A verbatim quote of the section. Plain text.")
    source_url: str = Field(description="The code PDF the section is from.")
    source_as_of: date = Field(description="The as-of date of that edition.")
    confidence: float = Field(
        ge=0, le=1, description="1 when declared; else the search's agreement, 0 to 1."
    )
    corrective_action: str = Field(description="What to do, from the model. Plain text.")
    match_method: MatchMethod
    match_method_text: str = Field(description="match_method in words.")


class FindingJudge(BaseModel):
    """A second, larger local model's advice on the finding, for the reviewer only. It
    changes nothing: the reviewer decides (docs/track6/rubric-v1.md)."""

    outcome: JudgeOutcome
    concerns: list[Criterion] = Field(
        description="The criteria the judge thinks the finding fails; empty: none, or not judged."
    )
    reason: NotJudgedReason | None = Field(description="not_judged only: why, as a code.")
    reason_text: str | None = Field(description="reason in words.")
    model: str = Field(description="ollama/<tag>@<digest> of the judge.")
    judge_version: str = Field(description="The judge's prompt version.")


class Finding(PublishedFinding):
    section_text: str = Field(description="The cited section's full text, as cited.")
    judge: FindingJudge | None = Field(
        description="The judge's advice; null when no judge ran for the report."
    )


class LeftOut(BaseModel):
    violation: ReportViolation
    reason: NotAnalysedReason
    reason_text: str = Field(description="The reason in words.")
    detail: str | None = Field(
        description="A fixed code that narrows the reason, never model text."
    )


class FindingReview(BaseModel):
    finding_id: int
    decision: FindingDecision
    criteria: list[Criterion] = Field(description="Rejected only: the criteria it fails.")
    comment: str | None


class PublishedReview(BaseModel):
    decision: Literal[ReportDecision.APPROVED]
    reviewer_display_name: str
    decided_at: datetime


class Review(BaseModel):
    decision: ReportDecision
    reviewer_display_name: str
    decided_at: datetime
    comment: str | None
    findings: list[FindingReview]


class PublishedReport(BaseModel):
    id: int
    bbl: Bbl
    generated_at: datetime
    model: str = Field(description="ollama/<tag>@<digest> of the model that wrote it.")
    rubric_version: str
    violations_as_of: dict[ViolationSource, datetime | None] = Field(
        description="When each source's violations were fetched; null: never."
    )
    corpus_version: int
    findings: list[PublishedFinding] = Field(description="The accepted findings only.")
    not_analysed: list[LeftOut]
    review: PublishedReview


class CorrectiveActionReport(BaseModel):
    id: int
    bbl: Bbl
    generated_at: datetime
    model: str
    rubric_version: str
    seed: int
    review_status: Literal["draft", "approved"] = Field(
        description="From the review; a rejected report stays a draft."
    )
    violations_as_of: dict[ViolationSource, datetime | None]
    corpus_version: int
    supersedes_report_id: int | None
    findings: list[Finding]
    not_analysed: list[LeftOut]
    review: Review | None


class ReasonCount(BaseModel):
    reason: NotAnalysedReason
    text: str
    count: int


class Coverage(BaseModel):
    open_violations: int = Field(
        description="Open (or unknown-status) violations cached for the lot now."
    )
    approved: int = Field(description="Accepted findings in the published report.")
    rejected_in_review: int = Field(description="Findings the reviewer rejected in it.")
    not_analysed: list[ReasonCount]


class Disclosure(BaseModel):
    approved_at: datetime
    model: str
    rubric_version: str
    corpus_version: int
    code_editions: list[str] = Field(description="The editions its findings cite.")


class Freshness(BaseModel):
    verdict: FreshnessVerdict
    reasons: list[FreshnessReason]


class CorrectiveActionsPublic(BaseModel):
    bbl: Bbl = Field(examples=[CANARY_BBL])
    report: PublishedReport | None = Field(description="The last approved report, or null.")
    notice: str | None = Field(description="One neutral sentence when nothing is published.")
    coverage: Coverage
    disclosure: Disclosure | None
    freshness: Freshness | None = Field(description="Of the published report; null without one.")


class WorkingReport(BaseModel):
    report: CorrectiveActionReport
    state: ReviewState
    freshness: Freshness


class RunProgress(BaseModel):
    done: int
    total: int | None


class RunInfo(BaseModel):
    id: int
    status: RunStatus
    progress: RunProgress
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None = Field(description="A failed run's code, e.g. worker_lost.")


class WorkerInfo(BaseModel):
    online: bool = Field(description="A worker beat within the last minute.")
    state: WorkerState | None = Field(description="The newest worker's state; null: none.")
    reason: str | None = Field(description="setup_incomplete only: why, as a code.")
    heartbeat_at: datetime | None


class CorrectiveActionsReviewer(CorrectiveActionsPublic):
    working: WorkingReport | None = Field(description="The newest report, in any state.")
    run: RunInfo | None = Field(description="The newest run for the lot.")
    worker: WorkerInfo


class FindingReviewRequest(BaseModel):
    finding_id: int
    decision: FindingDecision
    criteria: list[Criterion] = Field(
        default_factory=list, description="Required to reject, each once; none to accept."
    )
    comment: str | None = Field(default=None, max_length=MAX_COMMENT)

    @model_validator(mode="after")
    def _criteria_match_decision(self) -> Self:
        if len(set(self.criteria)) != len(self.criteria):
            raise ValueError("each criterion at most once")
        if (self.decision == FindingDecision.REJECTED) != bool(self.criteria):
            raise ValueError("a rejected finding names its criteria; an accepted one none")
        return self


class ReviewRequest(BaseModel):
    decision: ReportDecision
    comment: str | None = Field(default=None, max_length=MAX_COMMENT)
    findings: list[FindingReviewRequest] = Field(
        description="A decision on every finding of the report, each once."
    )

    @model_validator(mode="after")
    def _one_decision_per_finding(self) -> Self:
        ids = [finding.finding_id for finding in self.findings]
        if len(set(ids)) != len(ids):
            raise ValueError("each finding at most once")
        if (
            self.decision == ReportDecision.REJECTED
            and not (self.comment or "").strip()
            and all(f.decision == FindingDecision.ACCEPTED for f in self.findings)
        ):
            raise ValueError("a rejected report names a rejected finding or has a comment")
        return self
