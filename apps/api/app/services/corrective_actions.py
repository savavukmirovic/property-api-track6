"""Corrective-action reports for a lot: what anyone sees, what a reviewer sees, asking for
a report and reviewing one (Track 6, D9 and D14).

- Published: the newest report with an approved review, and of it only the accepted
  findings. A newer report waiting for review, or rejected, changes nothing a reader sees.
- Working: the newest report, whatever its review: awaiting review, approved, rejected.
- Freshness compares a report with the lot's cached violations now (an open violation it
  does not cover, a finding's violation closed since) and with the worker's current
  corpus and rubric.
- A run is asked for only when the lot was fetched, no report waits for review, and an
  open violation is cached; the database refuses a second active run and a full queue.
- A review decides on every finding of the newest report at once, and only once.

Every read is one snapshot (REPEATABLE READ), so the report, its review and the
violations it is compared with agree.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime
from urllib.parse import quote

from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import begin_snapshot
from app.errors import AppError
from app.repositories.corrective_actions import (
    LOT_FETCHED,
    ONE_ACTIVE_RUN,
    ONE_REVIEW,
    QUEUE_LIMIT,
    CorrectiveActionsRepository,
    FindingReviewRow,
    FindingRow,
    InputRow,
    ReportRow,
    ReviewRow,
    RunRow,
    WorkerRow,
    constraint_of,
)
from app.repositories.fetches import FetchRepository
from app.repositories.violations import ViolationsRepository
from app.schemas.corrective_actions import (
    MATCH_METHOD_TEXT,
    NOT_ANALYSED_TEXT,
    NOT_JUDGED_TEXT,
    CorrectiveActionReport,
    CorrectiveActionsPublic,
    CorrectiveActionsReviewer,
    Coverage,
    Criterion,
    Disclosure,
    Finding,
    FindingDecision,
    FindingJudge,
    FindingReview,
    Freshness,
    FreshnessReason,
    FreshnessVerdict,
    JudgeOutcome,
    LeftOut,
    MatchMethod,
    NotAnalysedReason,
    NotJudgedReason,
    PublishedFinding,
    PublishedReport,
    PublishedReview,
    ReasonCount,
    ReportDecision,
    ReportViolation,
    Review,
    ReviewRequest,
    ReviewState,
    RunInfo,
    RunProgress,
    RunStatus,
    WorkerInfo,
    WorkerState,
    WorkingReport,
)
from app.schemas.errors import ErrorCode
from app.schemas.property import ViolationStatus
from app.schemas.violation_records import ViolationRecord, ViolationSource
from app.security import Reviewer
from app.services.violation_records import FETCH_KEYS

NOTHING_PUBLISHED = "No corrective-action report has been approved for this property."

Ref = tuple[str, str]  # (source, violation ID): a violation ID is unique within its source


def analysable(records: Iterable[ViolationRecord]) -> list[ViolationRecord]:
    """The records a report would be given: a DOB BIS violation that names an ECB
    violation in the same list is the same violation twice, and only the ECB one counts
    (as agents/violations.py drops it)."""
    listed = list(records)
    ecb = {r.violation_id for r in listed if r.source == ViolationSource.ECB}
    return [
        r
        for r in listed
        if not (r.source == ViolationSource.DOB_BIS and r.ecb_violation_number in ecb)
    ]


def is_open(record: ViolationRecord) -> bool:
    """Open, or of a status the source cannot tell: the agents analyse both."""
    return record.status != ViolationStatus.CLOSED


def _ref(record: ViolationRecord) -> Ref:
    return (record.source.value, record.violation_id)


def _violation(row: InputRow) -> ReportViolation:
    return ReportViolation(
        source=ViolationSource(row.source),
        id=row.violation_id,
        status=None if row.status is None else ViolationStatus(row.status),
        violation_class=row.violation_class,
        issued_on=row.issued_on,
        description=row.description,
    )


def _judge(row: FindingRow) -> FindingJudge | None:
    if row.judge_outcome is None or row.judge_model is None or row.judge_version is None:
        return None
    reason = None if row.judge_reason is None else NotJudgedReason(row.judge_reason)
    return FindingJudge(
        outcome=JudgeOutcome(row.judge_outcome),
        concerns=[Criterion(c) for c in row.judge_concerns or ()],
        reason=reason,
        reason_text=None if reason is None else NOT_JUDGED_TEXT[reason],
        model=row.judge_model,
        judge_version=row.judge_version,
    )


def _finding(row: FindingRow, inputs: dict[Ref, InputRow]) -> Finding:
    method = MatchMethod(row.match_method)
    return Finding(
        id=row.id,
        violation=_violation(inputs[(row.source, row.violation_id)]),
        code_section=row.code_section,
        section_title=row.section_title,
        section_text=row.section_text,
        edition=row.edition,
        page=row.page,
        evidence=row.evidence,
        source_url=row.source_url,
        source_as_of=row.source_as_of,
        confidence=row.confidence,
        corrective_action=row.corrective_action,
        match_method=method,
        match_method_text=MATCH_METHOD_TEXT[method],
        judge=_judge(row),
    )


def _left_out(row: InputRow) -> LeftOut:
    # The database holds a reason on every input that is not a finding.
    reason = NotAnalysedReason(row.reason or "")
    return LeftOut(
        violation=_violation(row),
        reason=reason,
        reason_text=NOT_ANALYSED_TEXT[reason],
        detail=row.detail,
    )


def _review(row: ReviewRow) -> Review:
    return Review(
        decision=ReportDecision(row.decision),
        reviewer_display_name=row.reviewer_display_name,
        decided_at=row.decided_at,
        comment=row.comment,
        findings=[
            FindingReview(
                finding_id=f.finding_id,
                decision=FindingDecision(f.decision),
                criteria=[Criterion(c) for c in f.criteria],
                comment=f.comment,
            )
            for f in row.findings
        ],
    )


def _as_of(report: ReportRow) -> dict[ViolationSource, datetime | None]:
    found: dict[ViolationSource, datetime | None] = {}
    for source in ViolationSource:
        value = report.violations_as_of.get(source.value)
        found[source] = None if value is None else datetime.fromisoformat(str(value))
    return found


class _Loaded:
    """A report with what belongs to it, read in the caller's snapshot."""

    def __init__(
        self,
        row: ReportRow,
        inputs: Sequence[InputRow],
        findings: Sequence[FindingRow],
        review: ReviewRow | None,
    ) -> None:
        self.row = row
        self.inputs = list(inputs)
        self.by_ref = {(i.source, i.violation_id): i for i in inputs}
        self.findings = [_finding(f, self.by_ref) for f in findings]
        self.left_out = [_left_out(i) for i in inputs if i.outcome == "not_analysed"]
        self.review = None if review is None else _review(review)

    @property
    def state(self) -> ReviewState:
        if self.review is None:
            return ReviewState.AWAITING_REVIEW
        if self.review.decision == ReportDecision.APPROVED:
            return ReviewState.APPROVED
        return ReviewState.REJECTED

    def decisions(self) -> dict[int, FindingDecision]:
        return (
            {} if self.review is None else {f.finding_id: f.decision for f in self.review.findings}
        )

    def accepted(self) -> list[Finding]:
        decided = self.decisions()
        return [f for f in self.findings if decided.get(f.id) == FindingDecision.ACCEPTED]

    def full(self) -> CorrectiveActionReport:
        row = self.row
        return CorrectiveActionReport(
            id=row.id,
            bbl=row.bbl,
            generated_at=row.generated_at,
            model=row.model,
            rubric_version=row.rubric_version,
            seed=row.seed,
            review_status="approved" if self.state == ReviewState.APPROVED else "draft",
            violations_as_of=_as_of(row),
            corpus_version=row.corpus_version,
            supersedes_report_id=row.supersedes_report_id,
            findings=self.findings,
            not_analysed=self.left_out,
            review=self.review,
        )

    def published(self) -> PublishedReport:
        row, review = self.row, self.review
        if review is None or review.decision != ReportDecision.APPROVED:
            raise ValueError("only an approved report is published")
        return PublishedReport(
            id=row.id,
            bbl=row.bbl,
            generated_at=row.generated_at,
            model=row.model,
            rubric_version=row.rubric_version,
            violations_as_of=_as_of(row),
            corpus_version=row.corpus_version,
            findings=[
                PublishedFinding.model_validate(f, from_attributes=True) for f in self.accepted()
            ],
            not_analysed=self.left_out,
            review=PublishedReview(
                decision=ReportDecision.APPROVED,
                reviewer_display_name=review.reviewer_display_name,
                decided_at=review.decided_at,
            ),
        )


async def _load(repository: CorrectiveActionsRepository, row: ReportRow | None) -> _Loaded | None:
    if row is None:
        return None
    return _Loaded(
        row,
        await repository.inputs(row.id),
        await repository.findings(row.id),
        await repository.review(row.id),
    )


def freshness(
    report: _Loaded,
    findings: Sequence[Finding],
    records: Sequence[ViolationRecord],
    worker: WorkerRow | None,
) -> Freshness:
    """Whether ``report`` still says what a new one would: the same open violations, its
    findings' violations still open, and the worker's corpus and rubric unchanged."""
    now = {_ref(r): r for r in records}
    reasons: list[FreshnessReason] = []
    covered = {ref for ref, i in report.by_ref.items() if i.reason != NotAnalysedReason.CLOSED}
    if any(_ref(r) not in covered for r in records if is_open(r)):
        reasons.append(FreshnessReason.NEW_VIOLATIONS)
    refs = {(f.violation.source.value, f.violation.id) for f in findings}
    if any(ref not in now or not is_open(now[ref]) for ref in refs):
        reasons.append(FreshnessReason.VIOLATIONS_CLOSED)
    if worker is not None and (worker.corpus_version or 0) > report.row.corpus_version:
        reasons.append(FreshnessReason.CORPUS_CHANGED)
    if worker is not None and worker.rubric_version not in (None, report.row.rubric_version):
        reasons.append(FreshnessReason.RUBRIC_CHANGED)
    verdict = FreshnessVerdict.STALE if reasons else FreshnessVerdict.CURRENT
    return Freshness(verdict=verdict, reasons=reasons)


def _public(
    bbl: str,
    published: _Loaded | None,
    records: Sequence[ViolationRecord],
    worker: WorkerRow | None,
) -> CorrectiveActionsPublic:
    open_now = sum(1 for r in records if is_open(r))
    if published is None or published.review is None:
        return CorrectiveActionsPublic(
            bbl=bbl,
            report=None,
            notice=NOTHING_PUBLISHED,
            coverage=Coverage(
                open_violations=open_now, approved=0, rejected_in_review=0, not_analysed=[]
            ),
            disclosure=None,
            freshness=None,
        )
    report = published.published()
    decisions = Counter(published.decisions().values())
    reasons = Counter(item.reason for item in published.left_out)
    return CorrectiveActionsPublic(
        bbl=bbl,
        report=report,
        notice=None,
        coverage=Coverage(
            open_violations=open_now,
            approved=decisions[FindingDecision.ACCEPTED],
            rejected_in_review=decisions[FindingDecision.REJECTED],
            not_analysed=[
                ReasonCount(reason=reason, text=NOT_ANALYSED_TEXT[reason], count=reasons[reason])
                for reason in NotAnalysedReason
                if reasons[reason]
            ],
        ),
        disclosure=Disclosure(
            approved_at=published.review.decided_at,
            model=report.model,
            rubric_version=report.rubric_version,
            corpus_version=report.corpus_version,
            code_editions=sorted({f.edition for f in report.findings}),
        ),
        freshness=freshness(published, published.accepted(), records, worker),
    )


def _run(row: RunRow) -> RunInfo:
    return RunInfo(
        id=row.id,
        status=RunStatus(row.status),
        progress=RunProgress(done=row.progress_done, total=row.progress_total),
        requested_at=row.requested_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        error=row.error,
    )


def _worker(row: WorkerRow | None) -> WorkerInfo:
    if row is None:
        return WorkerInfo(online=False, state=None, reason=None, heartbeat_at=None)
    return WorkerInfo(
        online=row.online,
        state=WorkerState(row.state),
        reason=row.reason,
        heartbeat_at=row.heartbeat_at,
    )


def _db_unavailable(error: Exception) -> AppError:
    return AppError(ErrorCode.DB_UNAVAILABLE, "Database is not reachable or not ready")


async def get_public(session: AsyncSession, bbl: str) -> CorrectiveActionsPublic:
    try:
        await begin_snapshot(session)
        repository = CorrectiveActionsRepository(session)
        records = analysable(await ViolationsRepository(session).records(bbl))
        worker = await repository.worker()
        published = await _load(repository, await repository.newest_approved_report(bbl))
    except (OSError, SQLAlchemyError) as error:
        raise _db_unavailable(error) from error
    return _public(bbl, published, records, worker)


async def get_reviewer(session: AsyncSession, bbl: str) -> CorrectiveActionsReviewer:
    try:
        await begin_snapshot(session)
        repository = CorrectiveActionsRepository(session)
        records = analysable(await ViolationsRepository(session).records(bbl))
        worker = await repository.worker()
        published = await _load(repository, await repository.newest_approved_report(bbl))
        newest = await repository.newest_report(bbl)
        working = (
            published
            if published is not None and newest is not None and newest.id == published.row.id
            else await _load(repository, newest)
        )
        run = await repository.newest_run(bbl)
    except (OSError, SQLAlchemyError) as error:
        raise _db_unavailable(error) from error
    public = _public(bbl, published, records, worker)
    return CorrectiveActionsReviewer(
        **dict(public),
        working=None
        if working is None
        else WorkingReport(
            report=working.full(),
            state=working.state,
            freshness=freshness(working, working.findings, records, worker),
        ),
        run=None if run is None else _run(run),
        worker=_worker(worker),
    )


def requested_by(reviewer: Reviewer) -> str:
    """The run's ``requested_by``: the reviewer's subject, percent-encoded (no spaces)."""
    return "reviewer:" + quote(reviewer.sub, safe="")


async def request_run(session: AsyncSession, bbl: str, reviewer: Reviewer) -> RunInfo:
    """Queue a report for the lot, for ``reviewer``."""
    repository = CorrectiveActionsRepository(session)
    try:
        fetches = await FetchRepository(session).get_many(bbl, list(FETCH_KEYS.values()))
        if not any(record.last_success_at is not None for record in fetches.values()):
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"No violations have been fetched for BBL {bbl}. Open its profile once "
                "while online.",
            )
        newest = await repository.newest_report(bbl)
        if newest is not None and await repository.review(newest.id) is None:
            raise AppError(
                ErrorCode.DRAFT_PENDING_REVIEW,
                f"Report {newest.id} awaits review: approve or reject it first",
            )
        records = analysable(await ViolationsRepository(session).records(bbl))
        if not any(is_open(r) for r in records):
            raise AppError(ErrorCode.NOTHING_TO_ANALYSE, f"BBL {bbl} has no open violation cached")
        try:
            run = await repository.enqueue(
                bbl, requested_by(reviewer), None if newest is None else newest.id
            )
        except IntegrityError as error:
            raise _queue_refusal(error, bbl) from error
        await session.commit()
    except AppError:
        await session.rollback()
        raise
    except (OSError, SQLAlchemyError) as error:
        await session.rollback()
        raise _db_unavailable(error) from error
    return _run(run)


def _queue_refusal(error: DBAPIError, bbl: str) -> AppError:
    name = constraint_of(error)
    if name == ONE_ACTIVE_RUN:
        return AppError(ErrorCode.CONFLICT, f"A report for BBL {bbl} is already queued or running")
    if name == QUEUE_LIMIT:
        return AppError(ErrorCode.CONFLICT, "The queue is full; try again when a report is done")
    if name == LOT_FETCHED:
        return AppError(ErrorCode.NOT_FOUND, f"No violations have been fetched for BBL {bbl}")
    return _refused(error)


def _refused(error: DBAPIError) -> AppError:
    """A rule of the database that the API's own checks should have kept: a bug."""
    return AppError(ErrorCode.INTERNAL, f"The database refused the write ({constraint_of(error)})")


async def review_report(
    session: AsyncSession,
    bbl: str,
    report_id: int,
    reviewer: Reviewer,
    request: ReviewRequest,
) -> Review:
    """Decide on the lot's newest report and every finding of it, at once."""
    repository = CorrectiveActionsRepository(session)
    try:
        report = await repository.report(bbl, report_id)
        if report is None:
            raise AppError(ErrorCode.NOT_FOUND, f"No report {report_id} for BBL {bbl}")
        newest = await repository.newest_report(bbl)
        if newest is not None and newest.id != report_id:
            raise AppError(
                ErrorCode.CONFLICT, f"Report {newest.id} is newer: only the newest is reviewed"
            )
        if await repository.review(report_id) is not None:
            raise AppError(ErrorCode.CONFLICT, f"Report {report_id} has been reviewed already")
        finding_ids = {f.id for f in await repository.findings(report_id)}
        given = {f.finding_id for f in request.findings}
        if given != finding_ids:
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                f"Decide on each finding of report {report_id} once: "
                f"{len(finding_ids - given)} missing, {len(given - finding_ids)} unknown",
            )
        try:
            await repository.add_review(
                report_id,
                decision=request.decision.value,
                sub=reviewer.sub,
                display_name=reviewer.display_name,
                comment=_text(request.comment),
                findings=[
                    FindingReviewRow(
                        finding_id=f.finding_id,
                        decision=f.decision.value,
                        criteria=[c.value for c in f.criteria],
                        comment=_text(f.comment),
                    )
                    for f in request.findings
                ],
            )
            await session.commit()
        except IntegrityError as error:
            if constraint_of(error) == ONE_REVIEW:
                raise AppError(
                    ErrorCode.CONFLICT, f"Report {report_id} has been reviewed already"
                ) from error
            raise _refused(error) from error
        stored = await repository.review(report_id)
    except AppError:
        await session.rollback()
        raise
    except (OSError, SQLAlchemyError) as error:
        await session.rollback()
        raise _db_unavailable(error) from error
    if stored is None:  # pragma: no cover - committed just above
        raise AppError(ErrorCode.INTERNAL, "The review was not stored")
    return _review(stored)


def _text(value: str | None) -> str | None:
    """A comment as stored: trimmed, and none when blank."""
    if value is None or not value.strip():
        return None
    return value.strip()
