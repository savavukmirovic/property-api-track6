"""The corrective-action tables (migration 0013): reports and their reviews, the run
queue and the worker's status.

The agents write reports, runs' progress and the worker's status; the API reads them,
queues runs and writes reviews. The rules (one active run per lot, a review deciding on
every finding, append-only reports and reviews) are the database's: a refusal comes
back as an ``IntegrityError`` naming its constraint (``constraint_of``).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import RowMapping, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

# The constraints whose refusal the API names to a caller.
ONE_ACTIVE_RUN = "corrective_action_runs_one_active_idx"
QUEUE_LIMIT = "corrective_action_runs_queue_limit"
LOT_FETCHED = "corrective_action_runs_lot_fetched"
ONE_REVIEW = "corrective_action_reviews_report_id_key"


def constraint_of(error: DBAPIError) -> str | None:
    """The constraint a database refusal names (asyncpg), or None."""
    cause = getattr(error.orig, "__cause__", None)
    name = getattr(cause, "constraint_name", None)
    return str(name) if name else None


@dataclass(frozen=True, slots=True)
class ReportRow:
    id: int
    bbl: str
    generated_at: datetime
    model: str
    rubric_version: str
    seed: int
    violations_as_of: Mapping[str, Any]
    corpus_version: int
    supersedes_report_id: int | None


@dataclass(frozen=True, slots=True)
class InputRow:
    source: str
    violation_id: str
    status: str | None
    violation_class: str | None
    issued_on: date | None
    description: str | None
    outcome: str
    reason: str | None
    detail: str | None


@dataclass(frozen=True, slots=True)
class FindingRow:
    id: int
    source: str
    violation_id: str
    code_section: str
    section_title: str
    section_text: str
    edition: str
    page: int
    evidence: str
    source_url: str
    source_as_of: date
    corrective_action: str
    confidence: float
    match_method: str
    # The judge's advice (migration 0015): all null when no judge ran.
    judge_outcome: str | None = None
    judge_concerns: Sequence[str] | None = None
    judge_reason: str | None = None
    judge_model: str | None = None
    judge_version: str | None = None


@dataclass(frozen=True, slots=True)
class FindingReviewRow:
    finding_id: int
    decision: str
    criteria: Sequence[str]
    comment: str | None


@dataclass(frozen=True, slots=True)
class ReviewRow:
    id: int
    decision: str
    reviewer_display_name: str
    decided_at: datetime
    comment: str | None
    findings: Sequence[FindingReviewRow]


@dataclass(frozen=True, slots=True)
class RunRow:
    id: int
    status: str
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    progress_done: int
    progress_total: int | None
    error: str | None


@dataclass(frozen=True, slots=True)
class WorkerRow:
    state: str
    reason: str | None
    heartbeat_at: datetime
    corpus_version: int | None
    rubric_version: str | None
    online: bool


_REPORT_COLUMNS = """
    id, bbl, generated_at, model, rubric_version, seed, violations_as_of, corpus_version,
    supersedes_report_id
"""
_NEWEST_REPORT = text(
    f"""
    SELECT {_REPORT_COLUMNS} FROM corrective_action_reports
    WHERE bbl = :bbl ORDER BY id DESC LIMIT 1
    """  # noqa: S608 - a constant column list
)
_NEWEST_APPROVED = text(
    f"""
    SELECT {_REPORT_COLUMNS} FROM corrective_action_reports AS r
    WHERE r.bbl = :bbl AND EXISTS (
        SELECT 1 FROM corrective_action_reviews AS v
        WHERE v.report_id = r.id AND v.decision = 'approved'
    )
    ORDER BY r.id DESC LIMIT 1
    """  # noqa: S608 - a constant column list
)
_REPORT = text(
    f"SELECT {_REPORT_COLUMNS} FROM corrective_action_reports WHERE id = :id AND bbl = :bbl"  # noqa: S608
)
_INPUTS = text(
    """
    SELECT source, violation_id, status, violation_class, issued_on, description, outcome,
           reason, detail
    FROM corrective_action_inputs WHERE report_id = :id
    ORDER BY source, violation_id
    """
)
_FINDINGS = text(
    """
    SELECT f.id, f.source, f.violation_id, f.code_section, f.section_title, f.section_text,
           f.edition, f.page, f.evidence, f.source_url, f.source_as_of, f.corrective_action,
           f.confidence, f.match_method, j.outcome AS judge_outcome,
           j.concerns AS judge_concerns, j.reason AS judge_reason, j.model AS judge_model,
           j.judge_version
    FROM corrective_action_findings AS f
    LEFT JOIN corrective_action_finding_judgements AS j ON j.finding_id = f.id
    WHERE f.report_id = :id
    ORDER BY f.id
    """
)
_REVIEW = text(
    """
    SELECT id, decision, reviewer_display_name, decided_at, comment
    FROM corrective_action_reviews WHERE report_id = :id
    """
)
_FINDING_REVIEWS = text(
    """
    SELECT finding_id, decision, criteria, comment
    FROM corrective_action_finding_reviews WHERE review_id = :id
    ORDER BY finding_id
    """
)
_NEWEST_RUN = text(
    """
    SELECT id, status, requested_at, started_at, finished_at, progress_done, progress_total,
           error
    FROM corrective_action_runs WHERE bbl = :bbl ORDER BY id DESC LIMIT 1
    """
)
# The newest heartbeat. "Online" is the worker's own health window: a beat within a minute.
_WORKER = text(
    """
    SELECT state, reason, heartbeat_at, corpus_version, rubric_version,
           heartbeat_at > now() - interval '60 seconds' AS online
    FROM agents_worker_status ORDER BY heartbeat_at DESC LIMIT 1
    """
)
_ENQUEUE = text(
    """
    INSERT INTO corrective_action_runs (bbl, requested_by, supersedes_report_id)
    VALUES (:bbl, :requested_by, :supersedes)
    RETURNING id, status, requested_at, started_at, finished_at, progress_done,
              progress_total, error
    """
)
_INSERT_REVIEW = text(
    """
    INSERT INTO corrective_action_reviews
        (report_id, decision, reviewer_sub, reviewer_display_name, comment)
    VALUES (:report_id, :decision, :sub, :name, :comment)
    RETURNING id, decided_at
    """
)
_INSERT_FINDING_REVIEW = text(
    """
    INSERT INTO corrective_action_finding_reviews
        (review_id, report_id, finding_id, decision, criteria, comment)
    VALUES (:review_id, :report_id, :finding_id, :decision, CAST(:criteria AS text[]), :comment)
    """
)


def _report(row: RowMapping | None) -> ReportRow | None:
    return None if row is None else ReportRow(**row)


class CorrectiveActionsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def newest_report(self, bbl: str) -> ReportRow | None:
        return _report(
            (await self._session.execute(_NEWEST_REPORT, {"bbl": bbl})).mappings().first()
        )

    async def newest_approved_report(self, bbl: str) -> ReportRow | None:
        result = await self._session.execute(_NEWEST_APPROVED, {"bbl": bbl})
        return _report(result.mappings().first())

    async def report(self, bbl: str, report_id: int) -> ReportRow | None:
        result = await self._session.execute(_REPORT, {"bbl": bbl, "id": report_id})
        return _report(result.mappings().first())

    async def inputs(self, report_id: int) -> list[InputRow]:
        result = await self._session.execute(_INPUTS, {"id": report_id})
        return [InputRow(**row) for row in result.mappings()]

    async def findings(self, report_id: int) -> list[FindingRow]:
        result = await self._session.execute(_FINDINGS, {"id": report_id})
        return [FindingRow(**row) for row in result.mappings()]

    async def review(self, report_id: int) -> ReviewRow | None:
        row = (await self._session.execute(_REVIEW, {"id": report_id})).mappings().first()
        if row is None:
            return None
        result = await self._session.execute(_FINDING_REVIEWS, {"id": row["id"]})
        findings = [FindingReviewRow(**finding) for finding in result.mappings()]
        return ReviewRow(**row, findings=findings)

    async def newest_run(self, bbl: str) -> RunRow | None:
        row = (await self._session.execute(_NEWEST_RUN, {"bbl": bbl})).mappings().first()
        return None if row is None else RunRow(**row)

    async def worker(self) -> WorkerRow | None:
        row = (await self._session.execute(_WORKER)).mappings().first()
        return None if row is None else WorkerRow(**row)

    async def enqueue(self, bbl: str, requested_by: str, supersedes: int | None) -> RunRow:
        """Queue a run. The database refuses a second active run, a full queue and a lot
        never fetched (``constraint_of``: ONE_ACTIVE_RUN, QUEUE_LIMIT, LOT_FETCHED)."""
        result = await self._session.execute(
            _ENQUEUE, {"bbl": bbl, "requested_by": requested_by, "supersedes": supersedes}
        )
        return RunRow(**result.mappings().one())

    async def add_review(
        self,
        report_id: int,
        *,
        decision: str,
        sub: str,
        display_name: str,
        comment: str | None,
        findings: Sequence[FindingReviewRow],
    ) -> tuple[int, datetime]:
        """Write a review and its decision on each finding. The database refuses a second
        review of a report (ONE_REVIEW) and, at commit, one that leaves a finding out."""
        row = (
            await self._session.execute(
                _INSERT_REVIEW,
                {
                    "report_id": report_id,
                    "decision": decision,
                    "sub": sub,
                    "name": display_name,
                    "comment": comment,
                },
            )
        ).one()
        review_id, decided_at = int(row[0]), row[1]
        if findings:
            await self._session.execute(
                _INSERT_FINDING_REVIEW,
                [
                    {
                        "review_id": review_id,
                        "report_id": report_id,
                        "finding_id": finding.finding_id,
                        "decision": finding.decision,
                        "criteria": list(finding.criteria),
                        "comment": finding.comment,
                    }
                    for finding in findings
                ],
            )
        return review_id, decided_at
