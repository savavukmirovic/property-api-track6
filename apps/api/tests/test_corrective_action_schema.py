"""The corrective-action tables (migration 0013) keep their own rules.

Each test works in one transaction that is never committed; the deferred checks are run
with SET CONSTRAINTS ALL IMMEDIATE, as a commit would run them. A refusal is caught in a
savepoint, so the test goes on in the same transaction.
"""

import importlib.util
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import CursorResult, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.violation_records import FETCH_KEYS

BBL = "1008370012"
OTHER_BBL = "1015590019"
MODEL = "ollama/qwen3.5:9b-q4_K_M@sha256:" + "a" * 64
SECTION = "AC 28-301.1"
SECTION_TEXT = (
    "All buildings and all parts thereof and all other structures shall be maintained in a"
    " safe condition. All service equipment shall be maintained in good working order."
)
EVIDENCE = "All buildings and all parts thereof and all other structures shall be maintained"
REPORT_TABLES = (
    "corrective_action_reports",
    "corrective_action_inputs",
    "corrective_action_findings",
    "corrective_action_run_steps",
    "corrective_action_reviews",
    "corrective_action_finding_reviews",
    "corrective_action_finding_judgements",
)


def _migration() -> ModuleType:
    path = Path(__file__).parents[1] / "migrations/versions/0013_corrective_action_tables.py"
    spec = importlib.util.spec_from_file_location("migration_0013", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _run(session: AsyncSession, sql: str, params: Mapping[str, Any] | None = None) -> Any:
    result = await session.execute(text(sql), dict(params or {}))
    return result.scalar() if isinstance(result, CursorResult) and result.returns_rows else None


async def _refused(session: AsyncSession, sql: str, params: Mapping[str, Any] | None = None) -> str:
    """The constraint that refuses ``sql``; the transaction goes on without it."""
    savepoint = await session.begin_nested()
    try:
        await session.execute(text(sql), dict(params or {}))
        await _immediate(session)
    except DBAPIError as error:
        await savepoint.rollback()
        return _constraint(error)
    await savepoint.rollback()
    raise AssertionError(f"not refused: {sql}")


def _constraint(error: DBAPIError) -> str:
    """The constraint asyncpg names for a refusal."""
    return str(getattr(getattr(error.orig, "__cause__", None), "constraint_name", None))


async def _immediate(session: AsyncSession) -> None:
    """Run the deferred checks now, as a commit would; later ones wait again."""
    await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    await session.execute(text("SET CONSTRAINTS ALL DEFERRED"))


async def _fetched(session: AsyncSession, bbl: str = BBL, key: str = "hpd_violations") -> None:
    await _run(
        session,
        """
        INSERT INTO bbl_fetches (bbl, fetch_key, status, last_attempt_at, last_success_at)
        VALUES (:bbl, :key, 'ok', now(), now())
        """,
        {"bbl": bbl, "key": key},
    )


async def _queued(session: AsyncSession, bbl: str = BBL) -> int:
    return int(
        await _run(
            session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:bbl, 'cli')"
            " RETURNING id",
            {"bbl": bbl},
        )
    )


async def _start(session: AsyncSession, run_id: int) -> None:
    await _run(
        session,
        """
        UPDATE corrective_action_runs
        SET status = 'running', started_at = now(), heartbeat_at = now(), seed = 42
        WHERE id = :id
        """,
        {"id": run_id},
    )


async def _section(session: AsyncSession) -> None:
    document = await _run(
        session,
        """
        INSERT INTO corpus_documents
            (kind, sha256, page_count, fingerprint, edition, as_of, url, embed_model)
        VALUES ('code', :sha256, 3, 'f', '2022', '2024-01-01',
                'https://example.gov/title28.pdf', 'qwen3-embedding:0.6b')
        RETURNING id
        """,
        {"sha256": "b" * 64},
    )
    await _run(
        session,
        """
        INSERT INTO code_sections
            (section_key, document_id, title, page_start, page_end, text, page_breaks)
        VALUES (:key, :document, 'General', 2, 2, :text, '{}')
        """,
        {"key": SECTION, "document": document, "text": SECTION_TEXT},
    )


async def _report(session: AsyncSession, run_id: int, bbl: str = BBL) -> int:
    return int(
        await _run(
            session,
            """
            INSERT INTO corrective_action_reports
                (run_id, bbl, model, rubric_version, seed, violations_as_of, corpus_version)
            VALUES (:run, :bbl, :model, 'rubric-v1+abc', 42, '{"hpd": "2026-12-01"}', 1)
            RETURNING id
            """,
            {"run": run_id, "bbl": bbl, "model": MODEL},
        )
    )


async def _input(
    session: AsyncSession,
    report_id: int,
    violation_id: str,
    outcome: str = "finding",
    reason: str | None = None,
    detail: str | None = None,
) -> None:
    await _run(
        session,
        """
        INSERT INTO corrective_action_inputs
            (report_id, source, violation_id, status, violation_class, outcome, reason, detail)
        VALUES (:report, 'hpd', :violation, 'open', 'C', :outcome, :reason, :detail)
        """,
        {
            "report": report_id,
            "violation": violation_id,
            "outcome": outcome,
            "reason": reason,
            "detail": detail,
        },
    )


_FINDING = """
    INSERT INTO corrective_action_findings
        (report_id, source, violation_id, code_section, section_title, section_text, edition,
         page, evidence, source_url, source_as_of, corrective_action, confidence, match_method)
    VALUES (:report, 'hpd', :violation, :section, 'General', :text, '2022', 2, :evidence,
            'https://example.gov/title28.pdf', '2024-01-01', 'Repair it.', 1, 'declared')
    RETURNING id
"""


def _finding(report_id: int, violation_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "report": report_id,
        "violation": violation_id,
        "section": SECTION,
        "text": SECTION_TEXT,
        "evidence": EVIDENCE,
    } | overrides


async def _succeed(session: AsyncSession, run_id: int) -> None:
    await _run(
        session,
        "UPDATE corrective_action_runs SET status = 'succeeded', finished_at = now()"
        " WHERE id = :id",
        {"id": run_id},
    )


async def _written(session: AsyncSession) -> tuple[int, int, int]:
    """A succeeded run with its report: one finding and one input not analysed. Its ids:
    run, report, finding."""
    await _fetched(session)
    await _section(session)
    run_id = await _queued(session)
    await _start(session, run_id)
    report_id = await _report(session, run_id)
    await _input(session, report_id, "1001")
    await _input(session, report_id, "1002", "not_analysed", "law_not_in_corpus", "bc_1968")
    finding_id = int(await _run(session, _FINDING, _finding(report_id, "1001")))
    await _succeed(session, run_id)
    await _immediate(session)
    return run_id, report_id, finding_id


async def test_a_written_report_holds_its_rules(db_session: AsyncSession) -> None:
    _, report_id, _ = await _written(db_session)

    outcomes = await db_session.execute(
        text(
            "SELECT outcome, count(*) FROM corrective_action_inputs WHERE report_id = :id"
            " GROUP BY outcome"
        ),
        {"id": report_id},
    )
    assert {row[0]: row[1] for row in outcomes} == {"finding": 1, "not_analysed": 1}


async def test_no_key_points_at_a_track_1_table(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT conrelid::regclass::text, confrelid::regclass::text, confdeltype::text
            FROM pg_constraint
            WHERE contype = 'f'
                AND (conrelid::regclass::text LIKE 'corrective_action%'
                     OR conrelid::regclass::text = 'agents_worker_status')
            """
        )
    )
    targets = {(table, target, action) for table, target, action in result}

    assert {target for _, target, _ in targets} <= {
        "corrective_action_runs",
        "corrective_action_reports",
        "corrective_action_inputs",
        "corrective_action_findings",
        "corrective_action_reviews",
        "code_sections",
    }
    assert ("corrective_action_findings", "code_sections", "r") in targets


# The queue


async def test_one_active_run_per_lot(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    await _queued(db_session)

    assert (
        await _refused(
            db_session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:b, 'cli')",
            {"b": BBL},
        )
        == "corrective_action_runs_one_active_idx"
    )


async def test_a_lot_runs_again_after_its_run_ended(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _run(
        db_session,
        "UPDATE corrective_action_runs SET status = 'failed', finished_at = now(),"
        " error = 'worker_lost' WHERE id = :id",
        {"id": run_id},
    )

    assert await _queued(db_session) != run_id


async def test_the_queue_holds_five_runs(db_session: AsyncSession) -> None:
    lots = [f"10000000{n:02d}" for n in range(6)]
    for lot in lots:
        await _fetched(db_session, lot)
    for lot in lots[:5]:
        await _queued(db_session, lot)

    assert (
        await _refused(
            db_session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:b, 'cli')",
            {"b": lots[5]},
        )
        == "corrective_action_runs_queue_limit"
    )
    assert _migration().QUEUE_LIMIT == 5


@pytest.mark.parametrize(
    ("key", "succeeded"),
    [(None, False), ("dob_permits", True), ("hpd_violations", False)],
    ids=["never fetched", "permits only", "fetch failed"],
)
async def test_a_run_needs_the_lots_violations_fetched_once(
    db_session: AsyncSession, key: str | None, succeeded: bool
) -> None:
    if key is not None:
        await _run(
            db_session,
            """
            INSERT INTO bbl_fetches (bbl, fetch_key, status, last_attempt_at, last_success_at)
            VALUES (:bbl, :key, 'unavailable', now(), CASE WHEN :ok THEN now() END)
            """,
            {"bbl": OTHER_BBL, "key": key, "ok": succeeded},
        )

    assert (
        await _refused(
            db_session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:b, 'cli')",
            {"b": OTHER_BBL},
        )
        == "corrective_action_runs_lot_fetched"
    )


async def test_the_admission_function_names_every_violation_fetch_key(
    db_session: AsyncSession,
) -> None:
    body = await _run(
        db_session, "SELECT prosrc FROM pg_proc WHERE proname = 'corrective_action_runs_admit'"
    )

    assert set(_migration().VIOLATION_FETCH_KEYS) == set(FETCH_KEYS.values())
    for key in FETCH_KEYS.values():
        assert f"'{key}'" in body
    assert f">= {_migration().QUEUE_LIMIT} THEN" in body


@pytest.mark.parametrize(
    "requested_by", ["someone", "reviewer:", "reviewer:a b"], ids=["free", "empty", "space"]
)
async def test_a_run_is_requested_by_the_cli_or_a_reviewer(
    db_session: AsyncSession, requested_by: str
) -> None:
    await _fetched(db_session)

    assert (
        await _refused(
            db_session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:b, :by)",
            {"b": BBL, "by": requested_by},
        )
        == "corrective_action_runs_requested_by_check"
    )


async def test_a_run_is_queued_first(db_session: AsyncSession) -> None:
    await _fetched(db_session)

    assert (
        await _refused(
            db_session,
            """
        INSERT INTO corrective_action_runs
            (bbl, requested_by, status, started_at, heartbeat_at, seed)
        VALUES (:b, 'cli', 'running', now(), now(), 1)
        """,
            {"b": BBL},
        )
        == "corrective_action_runs_queued_first"
    )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        (
            "UPDATE corrective_action_runs SET status = 'succeeded', finished_at = now()"
            " WHERE id = :id",
            "corrective_action_runs_transition",
        ),
        (
            "UPDATE corrective_action_runs SET status = 'running', started_at = now()"
            " WHERE id = :id",
            "corrective_action_runs_started_check",
        ),
        (
            "UPDATE corrective_action_runs SET bbl = '1015590019' WHERE id = :id",
            "corrective_action_runs_transition",
        ),
        (
            "UPDATE corrective_action_runs SET status = 'failed', finished_at = now()"
            " WHERE id = :id",
            "corrective_action_runs_failed_check",
        ),
        (
            "UPDATE corrective_action_runs SET error = 'Model said no' WHERE id = :id",
            "corrective_action_runs_error_check",
        ),
    ],
    ids=["skips running", "starts without a seed", "moves lot", "fails silently", "free text"],
)
async def test_a_queued_run_moves_forward_only(
    db_session: AsyncSession, change: str, constraint: str
) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)

    assert await _refused(db_session, change, {"id": run_id}) == constraint


async def test_a_running_run_keeps_its_seed(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)

    assert (
        await _refused(
            db_session, "UPDATE corrective_action_runs SET seed = 7 WHERE id = :id", {"id": run_id}
        )
        == "corrective_action_runs_transition"
    )


async def test_an_ended_run_never_changes(db_session: AsyncSession) -> None:
    run_id, _, _ = await _written(db_session)

    assert (
        await _refused(
            db_session,
            "UPDATE corrective_action_runs SET heartbeat_at = now() WHERE id = :id",
            {"id": run_id},
        )
        == "corrective_action_runs_transition"
    )


async def test_a_run_succeeds_only_with_its_report(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)

    assert (
        await _refused(
            db_session,
            "UPDATE corrective_action_runs SET status = 'succeeded', finished_at = now()"
            " WHERE id = :id",
            {"id": run_id},
        )
        == "corrective_action_runs_reported"
    )


async def test_a_heartbeat_before_the_report_in_one_transaction_is_fine(
    db_session: AsyncSession,
) -> None:
    await _fetched(db_session)
    await _section(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)
    await _run(
        db_session,
        "UPDATE corrective_action_runs SET heartbeat_at = now(), progress_done = 1,"
        " progress_total = 1 WHERE id = :id",
        {"id": run_id},
    )
    report_id = await _report(db_session, run_id)
    await _input(db_session, report_id, "1001", "not_analysed", "no_match")
    await _succeed(db_session, run_id)

    await _immediate(db_session)


# The report


async def test_a_report_has_inputs(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)
    await _report(db_session, run_id)

    assert (
        await _refused(
            db_session,
            "UPDATE corrective_action_runs SET status = 'succeeded', finished_at = now()"
            " WHERE id = :id",
            {"id": run_id},
        )
        == "corrective_action_reports_complete"
    )


async def test_an_input_whose_outcome_is_a_finding_has_one(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)
    report_id = await _report(db_session, run_id)
    await _succeed(db_session, run_id)

    assert (
        await _refused(
            db_session,
            """
        INSERT INTO corrective_action_inputs (report_id, source, violation_id, outcome)
        VALUES (:report, 'hpd', '1001', 'finding')
        """,
            {"report": report_id},
        )
        == "corrective_action_reports_complete"
    )


async def test_a_report_names_its_runs_lot(db_session: AsyncSession) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)

    assert (
        await _refused(
            db_session,
            """
        INSERT INTO corrective_action_reports
            (run_id, bbl, model, rubric_version, seed, violations_as_of, corpus_version)
        VALUES (:run, :bbl, :model, 'rubric-v1', 42, '{}', 1)
        """,
            {"run": run_id, "bbl": OTHER_BBL, "model": MODEL},
        )
        == "corrective_action_reports_run_fkey"
    )


@pytest.mark.parametrize(
    ("model", "constraint"),
    [
        ("qwen3.5:9b", "corrective_action_reports_model_check"),
        ("ollama/qwen3.5:9b", "corrective_action_reports_model_check"),
    ],
)
async def test_a_report_names_its_model_by_digest(
    db_session: AsyncSession, model: str, constraint: str
) -> None:
    await _fetched(db_session)
    run_id = await _queued(db_session)
    await _start(db_session, run_id)

    assert (
        await _refused(
            db_session,
            """
        INSERT INTO corrective_action_reports
            (run_id, bbl, model, rubric_version, seed, violations_as_of, corpus_version)
        VALUES (:run, :bbl, :model, 'rubric-v1', 42, '{}', 1)
        """,
            {"run": run_id, "bbl": BBL, "model": model},
        )
        == constraint
    )


@pytest.mark.parametrize(
    ("outcome", "reason", "detail", "constraint"),
    [
        ("not_analysed", None, None, "corrective_action_inputs_reason_check"),
        ("not_analysed", "because", None, "corrective_action_inputs_reason_check"),
        (
            "not_analysed",
            "no_match",
            "The model said none",
            "corrective_action_inputs_reason_check",
        ),
        ("finding", "no_match", None, "corrective_action_inputs_reason_check"),
        ("finding", None, "bc_1968", "corrective_action_inputs_reason_check"),
        ("maybe", None, None, "corrective_action_inputs_outcome_check"),
    ],
    ids=["no reason", "free reason", "free detail", "finding with reason", "detail only", "maybe"],
)
async def test_an_input_not_analysed_says_why_in_codes(
    db_session: AsyncSession, outcome: str, reason: str | None, detail: str | None, constraint: str
) -> None:
    _, report_id, _ = await _written(db_session)

    assert (
        await _refused(
            db_session,
            """
        INSERT INTO corrective_action_inputs (report_id, source, violation_id, outcome, reason,
            detail)
        VALUES (:report, 'hpd', '1003', :outcome, :reason, :detail)
        """,
            {"report": report_id, "outcome": outcome, "reason": reason, "detail": detail},
        )
        == constraint
    )


async def test_the_reasons_are_the_plans_and_pr10s(db_session: AsyncSession) -> None:
    assert set(_migration().NOT_ANALYSED_REASONS) == {
        "closed",
        "cap",
        "budget",
        "law_not_in_corpus",
        "law_not_in_force",
        "no_match",
        "no_text",
        "guardrail_failed",
        "source_never_fetched",
    }


# Findings


@pytest.mark.parametrize("section", ["AC 28-999.9", "AC 28-301.1.9", "AC 28-301"])
async def test_a_finding_cites_a_section_in_the_corpus_exactly(
    db_session: AsyncSession, section: str
) -> None:
    _, report_id, _ = await _written(db_session)
    await _input(db_session, report_id, "1003")

    assert (
        await _refused(db_session, _FINDING, _finding(report_id, "1003", section=section))
        == "corrective_action_findings_code_section_fkey"
    )


async def test_a_finding_belongs_to_an_input_whose_outcome_is_one(
    db_session: AsyncSession,
) -> None:
    _, report_id, _ = await _written(db_session)

    assert (
        await _refused(db_session, _FINDING, _finding(report_id, "1002"))
        == "corrective_action_findings_input_fkey"
    )
    assert (
        await _refused(db_session, _FINDING, _finding(report_id, "9999"))
        == "corrective_action_findings_input_fkey"
    )


@pytest.mark.parametrize(
    "evidence",
    [
        "All buildings and all parts thereof and",
        "All buildings and all parts thereof shall be demolished at once",
        "",
    ],
    ids=["seven words", "not in the text", "empty"],
)
async def test_evidence_is_eight_words_of_the_cited_text(
    db_session: AsyncSession, evidence: str
) -> None:
    _, report_id, _ = await _written(db_session)
    await _input(db_session, report_id, "1003")

    assert (
        await _refused(db_session, _FINDING, _finding(report_id, "1003", evidence=evidence))
        == "corrective_action_findings_evidence_check"
    )


async def test_evidence_may_wrap_where_the_text_wraps(db_session: AsyncSession) -> None:
    _, report_id, _ = await _written(db_session)
    await _input(db_session, report_id, "1003")
    text_with_breaks = SECTION_TEXT.replace(" parts ", "\n parts ")

    await _run(
        db_session,
        _FINDING,
        _finding(report_id, "1003", text=text_with_breaks, evidence="  " + EVIDENCE + "\n"),
    )


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("confidence", 1.5, "corrective_action_findings_confidence_check"),
        ("page", 0, "corrective_action_findings_page_check"),
        ("source_url", "http://example.gov/a.pdf", "corrective_action_findings_source_url_check"),
        ("corrective_action", "  ", "corrective_action_findings_required_check"),
    ],
)
async def test_a_findings_fields_are_checked(
    db_session: AsyncSession, column: str, value: object, constraint: str
) -> None:
    _, report_id, _ = await _written(db_session)
    await _input(db_session, report_id, "1003")
    params = _finding(report_id, "1003") | {"value": value}
    statement = """
        INSERT INTO corrective_action_findings
            (report_id, source, violation_id, code_section, section_title, section_text,
             edition, page, evidence, source_url, source_as_of, corrective_action, confidence,
             match_method)
        SELECT :report, 'hpd', :violation, :section, 'General', :text, '2022', 2, :evidence,
            'https://example.gov/title28.pdf', '2024-01-01', 'Repair it.', 1, 'declared'
        """
    # The one column under test takes :value instead.
    replaced = {
        "confidence": ("'Repair it.', 1, 'declared'", "'Repair it.', :value, 'agent'"),
        "page": ("'2022', 2,", "'2022', :value,"),
        "source_url": ("'https://example.gov/title28.pdf'", ":value"),
        "corrective_action": ("'Repair it.'", ":value"),
    }[column]
    statement = statement.replace(*replaced)

    assert await _refused(db_session, statement, params) == constraint


async def test_a_declared_match_is_certain(db_session: AsyncSession) -> None:
    _, report_id, _ = await _written(db_session)
    await _input(db_session, report_id, "1003")

    assert (
        await _refused(
            db_session,
            _FINDING.replace("1, 'declared'", "0.5, 'declared'"),
            _finding(report_id, "1003"),
        )
        == "corrective_action_findings_match_method_check"
    )


async def test_a_cited_section_and_its_document_stay(db_session: AsyncSession) -> None:
    await _written(db_session)

    assert (
        await _refused(
            db_session, "DELETE FROM code_sections WHERE section_key = :key", {"key": SECTION}
        )
        == "corrective_action_findings_code_section_fkey"
    )
    assert (
        await _refused(
            db_session, "DELETE FROM corpus_documents WHERE sha256 = :sha", {"sha": "b" * 64}
        )
        == "corrective_action_findings_code_section_fkey"
    )


async def test_a_cited_section_may_move_to_a_new_edition(db_session: AsyncSession) -> None:
    await _written(db_session)
    await _run(
        db_session,
        "UPDATE code_sections SET text = 'All new text of the section.' WHERE section_key = :key",
        {"key": SECTION},
    )

    kept = await _run(
        db_session,
        "SELECT section_text FROM corrective_action_findings WHERE code_section = :key",
        {"key": SECTION},
    )
    assert kept == SECTION_TEXT


# Append-only


@pytest.mark.parametrize("table", REPORT_TABLES)
@pytest.mark.parametrize(
    "statement", ["UPDATE {table} SET {column} = {column}", "DELETE FROM {table}"]
)
async def test_the_report_tables_are_append_only(
    db_session: AsyncSession, table: str, statement: str
) -> None:
    run_id, report_id, finding_id = await _written(db_session)
    await _run(
        db_session,
        "INSERT INTO corrective_action_run_steps (run_id, step, verdict)"
        " VALUES (:id, 'route', 'info')",
        {"id": run_id},
    )
    await _review(db_session, report_id, finding_id, "approved", "accepted", [])
    await _run(db_session, _JUDGEMENT, _judgement(report_id, finding_id))
    column = {
        "corrective_action_reports": "seed",
        "corrective_action_inputs": "outcome",
        "corrective_action_findings": "evidence",
        "corrective_action_run_steps": "step",
        "corrective_action_reviews": "decision",
        "corrective_action_finding_reviews": "decision",
        "corrective_action_finding_judgements": "outcome",
    }[table]

    assert (
        await _refused(db_session, statement.format(table=table, column=column))
        == f"{table}_append_only"
    )


# Reviews


async def _review(
    session: AsyncSession,
    report_id: int,
    finding_id: int | None,
    decision: str,
    finding_decision: str,
    criteria: list[str],
) -> None:
    review_id = await _run(
        session,
        """
        INSERT INTO corrective_action_reviews
            (report_id, decision, reviewer_sub, reviewer_display_name)
        VALUES (:report, :decision, 'reviewer-1', 'A Reviewer')
        RETURNING id
        """,
        {"report": report_id, "decision": decision},
    )
    if finding_id is not None:
        await _run(
            session,
            """
            INSERT INTO corrective_action_finding_reviews
                (review_id, report_id, finding_id, decision, criteria)
            VALUES (:review, :report, :finding, :decision, :criteria)
            """,
            {
                "review": review_id,
                "report": report_id,
                "finding": finding_id,
                "decision": finding_decision,
                "criteria": criteria,
            },
        )
    await _immediate(session)


async def test_a_review_decides_on_every_finding(db_session: AsyncSession) -> None:
    _, report_id, _ = await _written(db_session)

    savepoint = await db_session.begin_nested()
    with pytest.raises(DBAPIError) as refused:
        await _review(db_session, report_id, None, "approved", "accepted", [])
    await savepoint.rollback()
    assert _constraint(refused.value) == "corrective_action_reviews_complete"


async def test_one_review_per_report(db_session: AsyncSession) -> None:
    _, report_id, finding_id = await _written(db_session)
    await _review(db_session, report_id, finding_id, "rejected", "rejected", ["R2"])

    savepoint = await db_session.begin_nested()
    with pytest.raises(DBAPIError) as refused:
        await _review(db_session, report_id, finding_id, "approved", "accepted", [])
    await savepoint.rollback()
    assert _constraint(refused.value) == "corrective_action_reviews_report_id_key"


@pytest.mark.parametrize(
    ("decision", "criteria"),
    [
        ("rejected", []),
        ("accepted", ["R1"]),
        ("rejected", ["R5"]),
        ("rejected", ["R1", "R1"]),
        ("rejected", ["R1", None]),
        ("maybe", []),
    ],
    ids=["reject without", "accept with", "unknown", "twice", "null", "maybe"],
)
async def test_a_rejection_names_its_criteria(
    db_session: AsyncSession, decision: str, criteria: list[str | None]
) -> None:
    _, report_id, finding_id = await _written(db_session)
    review_id = await _run(
        db_session,
        """
        INSERT INTO corrective_action_reviews
            (report_id, decision, reviewer_sub, reviewer_display_name)
        VALUES (:report, 'rejected', 'reviewer-1', 'A Reviewer') RETURNING id
        """,
        {"report": report_id},
    )

    refused = await _refused(
        db_session,
        """
        INSERT INTO corrective_action_finding_reviews
            (review_id, report_id, finding_id, decision, criteria)
        VALUES (:review, :report, :finding, :decision, CAST(:criteria AS text[]))
        """,
        {
            "review": review_id,
            "report": report_id,
            "finding": finding_id,
            "decision": decision,
            "criteria": criteria,
        },
    )
    assert refused.startswith("corrective_action_finding_reviews_")
    assert refused.endswith(("_criteria_check", "_decision_check"))


async def test_a_rejection_with_two_criteria_is_fine(db_session: AsyncSession) -> None:
    _, report_id, finding_id = await _written(db_session)

    await _review(db_session, report_id, finding_id, "rejected", "rejected", ["R1", "R4"])


async def test_a_finding_review_belongs_to_its_reports_review(db_session: AsyncSession) -> None:
    _, report_id, finding_id = await _written(db_session)
    review_id = await _run(
        db_session,
        """
        INSERT INTO corrective_action_reviews
            (report_id, decision, reviewer_sub, reviewer_display_name)
        VALUES (:report, 'approved', 'reviewer-1', 'A Reviewer') RETURNING id
        """,
        {"report": report_id},
    )

    assert await _refused(
        db_session,
        """
        INSERT INTO corrective_action_finding_reviews
            (review_id, report_id, finding_id, decision)
        VALUES (:review, :report, :finding, 'accepted')
        """,
        {"review": review_id, "report": report_id + 1000, "finding": finding_id},
    ) in {
        "corrective_action_finding_reviews_review_fkey",
        "corrective_action_finding_reviews_finding_fkey",
    }


# The worker's status


@pytest.mark.parametrize(
    ("state", "reason", "constraint"),
    [
        ("setup_incomplete", None, "agents_worker_status_reason_check"),
        ("ready", "models_missing", "agents_worker_status_reason_check"),
        ("setup_incomplete", "Models are missing", "agents_worker_status_reason_check"),
        ("sleeping", None, "agents_worker_status_state_check"),
    ],
)
async def test_the_worker_says_why_its_setup_is_incomplete_in_a_code(
    db_session: AsyncSession, state: str, reason: str | None, constraint: str
) -> None:
    assert (
        await _refused(
            db_session,
            """
        INSERT INTO agents_worker_status (worker, state, reason, heartbeat_at)
        VALUES ('w1', :state, :reason, now())
        """,
            {"state": state, "reason": reason},
        )
        == constraint
    )


# The judge's advice (migration 0015)

_JUDGEMENT = """
    INSERT INTO corrective_action_finding_judgements
        (report_id, finding_id, outcome, concerns, reason, model, judge_version)
    VALUES (:report, :finding, :outcome, :concerns, :reason, :model, 'judge-v1+abc')
"""


def _judgement(report_id: int, finding_id: int, **overrides: Any) -> dict[str, Any]:
    return {
        "report": report_id,
        "finding": finding_id,
        "outcome": "judged",
        "concerns": ["R3"],
        "reason": None,
        "model": MODEL,
    } | overrides


async def test_a_judgement_names_criteria_or_why_there_is_none(db_session: AsyncSession) -> None:
    _, report_id, finding_id = await _written(db_session)

    await _run(db_session, _JUDGEMENT, _judgement(report_id, finding_id))

    kept = await _run(
        db_session,
        "SELECT concerns FROM corrective_action_finding_judgements WHERE finding_id = :id",
        {"id": finding_id},
    )
    assert kept == ["R3"]


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"outcome": "maybe", "concerns": []}, "outcome_check"),
        ({"concerns": ["R5"]}, "concerns_check"),
        ({"concerns": ["R1", "R1"]}, "concerns_check"),
        ({"outcome": "not_judged", "reason": "budget"}, "concerns_check"),
        ({"reason": "budget"}, "reason_check"),
        ({"outcome": "not_judged", "concerns": [], "reason": None}, "reason_check"),
        ({"outcome": "not_judged", "concerns": [], "reason": "The judge was slow"}, "reason_check"),
        ({"model": "gpt-4o"}, "model_check"),
    ],
)
async def test_a_judgement_holds_codes_only(
    db_session: AsyncSession, overrides: dict[str, Any], constraint: str
) -> None:
    _, report_id, finding_id = await _written(db_session)

    refused = await _refused(db_session, _JUDGEMENT, _judgement(report_id, finding_id, **overrides))

    assert refused == f"corrective_action_finding_judgements_{constraint}"


async def test_a_finding_has_one_judgement_of_its_own_report(db_session: AsyncSession) -> None:
    _, report_id, finding_id = await _written(db_session)
    await _run(db_session, _JUDGEMENT, _judgement(report_id, finding_id))

    assert (
        await _refused(db_session, _JUDGEMENT, _judgement(report_id, finding_id))
        == "corrective_action_finding_judgements_pkey"
    )


async def test_a_judgement_names_its_findings_report(db_session: AsyncSession) -> None:
    _, report_id, finding_id = await _written(db_session)

    assert (
        await _refused(db_session, _JUDGEMENT, _judgement(report_id + 1, finding_id))
        == "corrective_action_finding_judgements_finding_fkey"
    )
