"""The corrective-action tables, as the agents write them (migration 0013).

The queue: ``enqueue`` asks for a run (``make agents-report``; the API asks for the
reviewer), ``claim`` takes the oldest queued run and starts it with its seed,
``heartbeat`` says the run is alive and how far it got, ``fail`` ends it with an error
code, and ``fail_lost`` ends the runs whose worker stopped beating. ``write_report``
writes a run's report and ends the run in the caller's transaction, after the Layer-1
gate (agents/checks.py) passes on the corpus as it is. ``record_step`` keeps the trace,
``set_worker_status`` the worker's state for the API.

The database holds the rules; a refusal comes back as ``QueueError`` with a code for the
queue's own rules, or as the database's error for anything else.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Final, Literal

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from agents import checks
from agents.models import CODE_PATTERN, ReportDraft, ViolationRef

LOST_AFTER: Final = timedelta(minutes=2)
WORKER_LOST: Final = "worker_lost"

_ENQUEUE: Final = text(
    """
    INSERT INTO corrective_action_runs (bbl, requested_by, supersedes_report_id)
    VALUES (:bbl, :requested_by, :supersedes)
    RETURNING id
    """
)
_CLAIM: Final = text(
    """
    SELECT id, bbl, requested_by, supersedes_report_id FROM corrective_action_runs
    WHERE status = 'queued'
    ORDER BY requested_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
    """
)
_START: Final = text(
    """
    UPDATE corrective_action_runs
    SET status = 'running', started_at = now(), heartbeat_at = now(), seed = :seed
    WHERE id = :id
    """
)
_HEARTBEAT: Final = text(
    """
    UPDATE corrective_action_runs
    SET heartbeat_at = now(),
        progress_done = coalesce(:done, progress_done),
        progress_total = coalesce(:total, progress_total)
    WHERE id = :id AND status = 'running'
    """
)
_FAIL: Final = text(
    """
    UPDATE corrective_action_runs SET status = 'failed', finished_at = now(), error = :error
    WHERE id = :id AND status IN ('queued', 'running')
    """
)
_FAIL_LOST: Final = text(
    """
    UPDATE corrective_action_runs SET status = 'failed', finished_at = now(), error = :error
    WHERE status = 'running' AND heartbeat_at < now() - CAST(:after AS interval)
    RETURNING id
    """
)
_SUCCEED: Final = text(
    """
    UPDATE corrective_action_runs
    SET status = 'succeeded', finished_at = now(), heartbeat_at = now()
    WHERE id = :id AND status = 'running' AND bbl = :bbl
    """
)
_INSERT_REPORT: Final = text(
    """
    INSERT INTO corrective_action_reports
        (run_id, bbl, model, rubric_version, seed, violations_as_of, corpus_version,
         supersedes_report_id)
    VALUES (:run_id, :bbl, :model, :rubric_version, :seed, CAST(:violations_as_of AS jsonb),
            :corpus_version, :supersedes_report_id)
    RETURNING id
    """
)
_INSERT_INPUT: Final = text(
    """
    INSERT INTO corrective_action_inputs
        (report_id, source, violation_id, status, violation_class, violation_type, issued_on,
         description, law_texts, balance_due, outcome, reason, detail)
    VALUES (:report_id, :source, :violation_id, :status, :violation_class, :violation_type,
            :issued_on, :description, :law_texts, :balance_due, :outcome, :reason, :detail)
    """
)
_INSERT_FINDING: Final = text(
    """
    INSERT INTO corrective_action_findings
        (report_id, source, violation_id, code_section, section_title, section_text, edition,
         page, evidence, source_url, source_as_of, corrective_action, confidence, match_method)
    VALUES (:report_id, :source, :violation_id, :code_section, :section_title, :section_text,
            :edition, :page, :evidence, :source_url, :source_as_of, :corrective_action,
            :confidence, :match_method)
    """
)
# A finding's id comes from its report and violation: findings go in as one batch.
_INSERT_JUDGEMENT: Final = text(
    """
    INSERT INTO corrective_action_finding_judgements
        (report_id, finding_id, outcome, concerns, reason, model, judge_version)
    SELECT f.report_id, f.id, :outcome, :concerns, :reason, :model, :judge_version
    FROM corrective_action_findings AS f
    WHERE f.report_id = :report_id AND f.source = :source AND f.violation_id = :violation_id
    """
)
_INSERT_STEP: Final = text(
    """
    INSERT INTO corrective_action_run_steps
        (run_id, source, violation_id, step, attempt, model, prompt_hash, raw_output, verdict,
         reason, duration_ms, eval_count, eval_duration_ns)
    VALUES (:run_id, :source, :violation_id, :step, :attempt, :model, :prompt_hash,
            :raw_output, :verdict, :reason, :duration_ms, :eval_count, :eval_duration_ns)
    """
)
_WORKER_STATUS: Final = text(
    """
    INSERT INTO agents_worker_status
        (worker, state, reason, heartbeat_at, model, corpus_version, rubric_version)
    VALUES (:worker, :state, :reason, now(), :model, :corpus_version, :rubric_version)
    ON CONFLICT (worker) DO UPDATE SET
        state = EXCLUDED.state,
        reason = EXCLUDED.reason,
        heartbeat_at = EXCLUDED.heartbeat_at,
        model = EXCLUDED.model,
        corpus_version = EXCLUDED.corpus_version,
        rubric_version = EXCLUDED.rubric_version
    """
)


class QueueRefusal(StrEnum):
    """Why the queue refused a run, as the API names it to the reviewer."""

    ALREADY_ACTIVE = "already_active"
    QUEUE_FULL = "queue_full"
    LOT_NEVER_FETCHED = "lot_never_fetched"


_QUEUE_CONSTRAINTS: Final = {
    "corrective_action_runs_one_active_idx": QueueRefusal.ALREADY_ACTIVE,
    "corrective_action_runs_queue_limit": QueueRefusal.QUEUE_FULL,
    "corrective_action_runs_lot_fetched": QueueRefusal.LOT_NEVER_FETCHED,
}


class QueueError(ValueError):
    """The queue refused a run, for ``refusal``."""

    def __init__(self, refusal: QueueRefusal) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal


class GateError(ValueError):
    """The Layer-1 gate refused a report: each finding's violation and why."""

    def __init__(self, refused: list[tuple[ViolationRef, checks.Refusal]]) -> None:
        super().__init__(", ".join(f"{ref}: {refusal}" for ref, refusal in refused))
        self.refused = refused


@dataclass(frozen=True, slots=True)
class Run:
    """A run the worker has started."""

    id: int
    bbl: str
    requested_by: str
    supersedes_report_id: int | None
    seed: int


@dataclass(frozen=True, slots=True)
class RunStep:
    """One line of a run's trace."""

    step: str
    verdict: Literal["accepted", "rejected", "error", "info"]
    violation: ViolationRef | None = None
    attempt: int = 1
    model: str | None = None
    prompt_hash: str | None = None
    raw_output: str | None = None
    reason: str | None = None
    duration_ms: int | None = None
    eval_count: int | None = None
    eval_duration_ns: int | None = None


def constraint_of(error: IntegrityError) -> str | None:
    """The constraint that refused, as psycopg reports it."""
    diag = getattr(error.orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    return str(name) if name else None


def seed_for(run_id: int) -> int:
    """The run's seed, from its id: the same run id always gets the same seed."""
    digest = hashlib.sha256(f"corrective-action-run:{run_id}".encode()).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFF_FFFF


def enqueue(
    connection: Connection,
    bbl: str,
    *,
    requested_by: str = "cli",
    supersedes_report_id: int | None = None,
) -> int:
    """Queue a run for ``bbl``, in the caller's transaction. Its id."""
    savepoint = connection.begin_nested()
    try:
        run_id = connection.execute(
            _ENQUEUE,
            {"bbl": bbl, "requested_by": requested_by, "supersedes": supersedes_report_id},
        ).scalar_one()
    except IntegrityError as error:
        savepoint.rollback()
        refusal = _QUEUE_CONSTRAINTS.get(constraint_of(error) or "")
        if refusal is None:
            raise
        raise QueueError(refusal) from None
    savepoint.commit()
    return int(run_id)


def claim(connection: Connection) -> Run | None:
    """Start the oldest queued run nobody else is taking, in the caller's transaction."""
    row = connection.execute(_CLAIM).one_or_none()
    if row is None:
        return None
    seed = seed_for(row.id)
    connection.execute(_START, {"id": row.id, "seed": seed})
    return Run(
        id=row.id,
        bbl=row.bbl,
        requested_by=row.requested_by,
        supersedes_report_id=row.supersedes_report_id,
        seed=seed,
    )


def heartbeat(
    connection: Connection, run_id: int, *, done: int | None = None, total: int | None = None
) -> bool:
    """Say the run is alive, and how far it got. False if it is no longer running."""
    result = connection.execute(_HEARTBEAT, {"id": run_id, "done": done, "total": total})
    return result.rowcount == 1


def _code(value: str) -> str:
    if not re.fullmatch(CODE_PATTERN, value):
        raise ValueError(f"not a code: {value!r}")
    return value


def fail(connection: Connection, run_id: int, error: str) -> bool:
    """End a queued or running run with ``error``, a code. False if it had ended."""
    result = connection.execute(_FAIL, {"id": run_id, "error": _code(error)})
    return result.rowcount == 1


def fail_lost(connection: Connection, *, after: timedelta = LOST_AFTER) -> list[int]:
    """End the running runs whose last heartbeat is older than ``after``. Their ids."""
    rows = connection.execute(
        _FAIL_LOST, {"error": WORKER_LOST, "after": f"{after.total_seconds()} seconds"}
    )
    return sorted(int(run_id) for run_id in rows.scalars())


def record_step(connection: Connection, run_id: int, step: RunStep) -> None:
    """Add a line to the run's trace."""
    connection.execute(
        _INSERT_STEP,
        {
            "run_id": run_id,
            "source": step.violation.source if step.violation else None,
            "violation_id": step.violation.violation_id if step.violation else None,
            "step": _code(step.step),
            "attempt": step.attempt,
            "model": step.model,
            "prompt_hash": step.prompt_hash,
            "raw_output": step.raw_output,
            "verdict": step.verdict,
            "reason": step.reason,
            "duration_ms": step.duration_ms,
            "eval_count": step.eval_count,
            "eval_duration_ns": step.eval_duration_ns,
        },
    )


def write_report(connection: Connection, report: ReportDraft) -> int:
    """Write ``report`` and end its run as succeeded, in the caller's transaction, if the
    gate passes on the corpus as it is now. The report's id.

    The database's deferred checks run here too, so a refusal comes back from this call,
    not from the caller's commit.
    """
    cited = {finding.citation.code_section for finding in report.findings}
    refused = checks.gate(
        report, checks.read_sections(connection, cited), checks.known_keys(connection)
    )
    if refused:
        raise GateError(refused)
    report_id = connection.execute(
        _INSERT_REPORT,
        {
            "run_id": report.run_id,
            "bbl": report.bbl,
            "model": report.model,
            "rubric_version": report.rubric_version,
            "seed": report.seed,
            "violations_as_of": _as_of_json(report),
            "corpus_version": report.corpus_version,
            "supersedes_report_id": report.supersedes_report_id,
        },
    ).scalar_one()
    outcomes = {finding.violation: ("finding", None, None) for finding in report.findings} | {
        entry.violation: ("not_analysed", entry.reason.value, entry.detail)
        for entry in report.not_analysed
    }
    connection.execute(
        _INSERT_INPUT,
        [
            {
                "report_id": report_id,
                "source": violation.source,
                "violation_id": violation.violation_id,
                "status": violation.status,
                "violation_class": violation.violation_class,
                "violation_type": violation.violation_type,
                "issued_on": violation.issued_on,
                "description": violation.description,
                "law_texts": list(violation.law_texts),
                "balance_due": violation.balance_due,
                "outcome": outcomes[violation.ref][0],
                "reason": outcomes[violation.ref][1],
                "detail": outcomes[violation.ref][2],
            }
            for violation in report.inputs
        ],
    )
    if report.findings:
        connection.execute(
            _INSERT_FINDING,
            [
                {
                    "report_id": report_id,
                    "source": finding.violation.source,
                    "violation_id": finding.violation.violation_id,
                    **finding.citation.model_dump(),
                    "evidence": finding.evidence,
                    "corrective_action": finding.corrective_action,
                    "confidence": finding.confidence,
                    "match_method": finding.match_method.value,
                }
                for finding in report.findings
            ],
        )
    if report.judgements:
        connection.execute(
            _INSERT_JUDGEMENT,
            [
                {
                    "report_id": report_id,
                    "source": judgement.violation.source,
                    "violation_id": judgement.violation.violation_id,
                    "outcome": "judged" if judgement.not_judged is None else "not_judged",
                    "concerns": list(judgement.concerns),
                    "reason": None if judgement.not_judged is None else judgement.not_judged.value,
                    "model": judgement.model,
                    "judge_version": judgement.judge_version,
                }
                for judgement in report.judgements
            ],
        )
    ended = connection.execute(_SUCCEED, {"id": report.run_id, "bbl": report.bbl})
    if ended.rowcount != 1:
        raise ValueError(f"run {report.run_id} is not running for lot {report.bbl}")
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    connection.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    return int(report_id)


def _as_of_json(report: ReportDraft) -> str:
    return json.dumps(
        {
            source: None if as_of is None else as_of.isoformat()
            for source, as_of in sorted(report.violations_as_of.items())
        }
    )


def set_worker_status(
    connection: Connection,
    worker: str,
    state: Literal["ready", "busy", "setup_incomplete"],
    *,
    reason: str | None = None,
    model: str | None = None,
    corpus_version: int | None = None,
    rubric_version: str | None = None,
) -> None:
    """Say how the worker is, for the API: with a reason code when setup is incomplete,
    and the corpus and rubric it would write a report under (the API's freshness)."""
    connection.execute(
        _WORKER_STATUS,
        {
            "worker": worker,
            "state": state,
            "reason": None if reason is None else _code(reason),
            "model": model,
            "corpus_version": corpus_version,
            "rubric_version": rubric_version,
        },
    )
