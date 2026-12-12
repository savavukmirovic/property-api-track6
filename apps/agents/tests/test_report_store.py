"""The queue and the report tables as the worker writes them (agents/report_store.py).

Most tests work on ``migrated_db`` in one transaction that is rolled back; the claim
test needs two sessions that see each other's commits, so it uses ``loader_engine``.
"""

import re
from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import IntegrityError

from agents import checks, report_store
from agents.models import (
    CRITERIA,
    Citation,
    Finding,
    MatchMethod,
    NotAnalysedReason,
    ViolationRef,
)
from agents.report_store import GateError, QueueError, QueueRefusal, RunStep
from agents.settings import Settings
from tests import search_corpus
from tests.report_rows import BBL, OTHER_BBL, draft, fetched, finding, left_out, violation


@pytest.fixture
def connection(migrated_db: Settings) -> Iterator[Connection]:
    engine = create_engine(migrated_db.database_url)
    with engine.connect() as connection:
        connection.begin()
        try:
            yield connection
        finally:
            connection.rollback()
    engine.dispose()


@pytest.fixture
def corpus(connection: Connection) -> Connection:
    """Title 28 chapter 3 and the HMC of tests/search_corpus.py, and the demo lot."""
    search_corpus.write(
        connection, search_corpus.document("ac28", "AC 28-3"), search_corpus.TITLE_28
    )
    search_corpus.write(connection, search_corpus.document("hmc", "AC 27-2"), search_corpus.HMC)
    fetched(connection)
    return connection


def scalar(connection: Connection, query: str, **parameters: object) -> object:
    return connection.execute(text(query), parameters).scalar()


# The queue


def test_a_queued_run_is_claimed_with_its_seed(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)

    run = report_store.claim(corpus)

    assert run is not None
    assert (run.id, run.bbl, run.requested_by, run.seed) == (
        run_id,
        BBL,
        "cli",
        report_store.seed_for(run_id),
    )
    assert scalar(
        corpus, "SELECT status FROM corrective_action_runs WHERE id = :id", id=run_id
    ) == ("running")
    assert report_store.claim(corpus) is None


def test_the_seed_comes_from_the_run_id() -> None:
    seeds = {report_store.seed_for(run_id) for run_id in range(1, 200)}
    assert len(seeds) == 199
    assert all(0 <= seed < 2**31 for seed in seeds)
    assert report_store.seed_for(7) == report_store.seed_for(7)


@pytest.mark.parametrize(
    ("setup", "refusal"),
    [
        ("active", QueueRefusal.ALREADY_ACTIVE),
        ("full", QueueRefusal.QUEUE_FULL),
        ("never fetched", QueueRefusal.LOT_NEVER_FETCHED),
    ],
)
def test_the_queue_says_why_it_refuses(
    connection: Connection, setup: str, refusal: QueueRefusal
) -> None:
    fetched(connection)
    bbl = BBL
    if setup == "active":
        report_store.enqueue(connection, BBL)
    elif setup == "full":
        for n in range(5):
            lot = f"10000000{n:02d}"
            fetched(connection, lot)
            report_store.enqueue(connection, lot)
    else:
        bbl = OTHER_BBL

    with pytest.raises(QueueError) as error:
        report_store.enqueue(connection, bbl)

    assert error.value.refusal is refusal
    # The transaction goes on.
    assert scalar(connection, "SELECT 1") == 1


def test_a_reviewer_asks_by_their_subject(connection: Connection) -> None:
    fetched(connection)
    fetched(connection, OTHER_BBL)
    run_id = report_store.enqueue(connection, BBL, requested_by="reviewer:abc-123")
    assert scalar(
        connection, "SELECT requested_by FROM corrective_action_runs WHERE id = :id", id=run_id
    ) == ("reviewer:abc-123")
    with pytest.raises(IntegrityError):
        report_store.enqueue(connection, OTHER_BBL, requested_by="someone")


def test_a_heartbeat_counts_progress_until_the_run_ends(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    report_store.claim(corpus)

    assert report_store.heartbeat(corpus, run_id, done=0, total=3)
    assert report_store.heartbeat(corpus, run_id, done=2)
    progress = corpus.execute(
        text("SELECT progress_done, progress_total FROM corrective_action_runs WHERE id = :id"),
        {"id": run_id},
    ).one()
    assert tuple(progress) == (2, 3)

    assert report_store.fail(corpus, run_id, "budget_exceeded")
    assert not report_store.heartbeat(corpus, run_id, done=3)
    assert not report_store.fail(corpus, run_id, "again")


def test_a_failure_is_a_code(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    with pytest.raises(ValueError, match="not a code"):
        report_store.fail(corpus, run_id, "Ollama said: out of memory")


def test_a_run_whose_worker_stopped_beating_fails_as_lost(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    report_store.claim(corpus)
    assert report_store.fail_lost(corpus) == []

    corpus.execute(
        text(
            "UPDATE corrective_action_runs SET heartbeat_at = now() - interval '3 minutes'"
            " WHERE id = :id"
        ),
        {"id": run_id},
    )

    assert report_store.fail_lost(corpus) == [run_id]
    row = corpus.execute(
        text("SELECT status, error FROM corrective_action_runs WHERE id = :id"), {"id": run_id}
    ).one()
    assert tuple(row) == ("failed", "worker_lost")


def test_two_workers_never_claim_the_same_run(loader_engine: Engine) -> None:
    with loader_engine.begin() as setup:
        fetched(setup)
        fetched(setup, OTHER_BBL)
        first = report_store.enqueue(setup, BBL)
        second = report_store.enqueue(setup, OTHER_BBL)

    with loader_engine.connect() as one, loader_engine.connect() as two, one.begin():
        taken = report_store.claim(one)
        with two.begin():
            other = report_store.claim(two)
            assert report_store.claim(two) is None

    assert taken is not None and other is not None
    assert (taken.id, other.id) == (first, second)


# Reports


def test_a_report_is_written_with_its_run(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    run = report_store.claim(corpus)
    assert run is not None
    one, two, three = violation("1"), violation("2"), violation("3", "ecb")
    found = finding(corpus, one.ref)

    report_id = report_store.write_report(
        corpus,
        draft(
            run,
            [one, two, three],
            [found],
            [
                left_out(two.ref, NotAnalysedReason.LAW_NOT_IN_CORPUS, "bc_1968"),
                left_out(three.ref, NotAnalysedReason.CAP),
            ],
        ),
    )

    assert scalar(
        corpus, "SELECT status FROM corrective_action_runs WHERE id = :id", id=run_id
    ) == ("succeeded")
    outcomes = corpus.execute(
        text(
            "SELECT source, violation_id, outcome, reason, detail FROM corrective_action_inputs"
            " WHERE report_id = :id ORDER BY source, violation_id"
        ),
        {"id": report_id},
    ).all()
    assert [tuple(row) for row in outcomes] == [
        ("ecb", "3", "not_analysed", "cap", None),
        ("hpd", "1", "finding", None, None),
        ("hpd", "2", "not_analysed", "law_not_in_corpus", "bc_1968"),
    ]
    stored = corpus.execute(
        text(
            "SELECT code_section, page, evidence, edition, source_url FROM"
            " corrective_action_findings WHERE report_id = :id"
        ),
        {"id": report_id},
    ).one()
    assert tuple(stored) == (
        "AC 28-301.1",
        1,
        found.evidence,
        found.citation.edition,
        found.citation.source_url,
    )


def test_a_report_without_findings_is_written_too(corpus: Connection) -> None:
    report_store.enqueue(corpus, BBL)
    run = report_store.claim(corpus)
    assert run is not None
    one = violation("1")

    report_store.write_report(
        corpus, draft(run, [one], [], [left_out(one.ref, NotAnalysedReason.NO_MATCH)])
    )


def _made_up(ref: ViolationRef, key: str) -> Finding:
    return Finding(
        violation=ref,
        citation=Citation(
            code_section=key,
            section_title="Made up",
            section_text="All buildings and all parts thereof and all other structures.",
            edition="2022",
            page=1,
            source_url="https://www.nyc.gov/title28.pdf",
            source_as_of=date(2026, 4, 17),
        ),
        evidence="All buildings and all parts thereof and all other structures.",
        corrective_action="Repair it.",
        confidence=0.5,
        match_method=MatchMethod.AGENT,
    )


@pytest.mark.parametrize(
    ("key", "refusal"),
    [
        ("AC 28-399.9", checks.Refusal.SECTION_NOT_IN_CORPUS),
        ("AC 28-301.1.9", checks.Refusal.SECTION_NOT_IN_CORPUS),
        ("AC 28-303.1", checks.Refusal.SECTION_NOT_IN_FORCE),
        ("AC 28-301.1", checks.Refusal.CITATION_CHANGED),
    ],
    ids=["unknown", "child of a stored one", "repealed", "text not the stored one"],
)
def test_the_gate_refuses_a_made_up_citation_and_writes_nothing(
    corpus: Connection, key: str, refusal: checks.Refusal
) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    run = report_store.claim(corpus)
    assert run is not None
    one = violation("1")

    with pytest.raises(GateError) as error:
        report_store.write_report(corpus, draft(run, [one], [_made_up(one.ref, key)]))

    assert error.value.refused == [(one.ref, refusal)]
    assert scalar(corpus, "SELECT count(*) FROM corrective_action_reports") == 0
    assert scalar(
        corpus, "SELECT status FROM corrective_action_runs WHERE id = :id", id=run_id
    ) == ("running")


def test_a_report_is_written_only_for_its_running_run(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    run = report_store.claim(corpus)
    assert run is not None
    report_store.fail(corpus, run_id, "worker_lost")
    one = violation("1")

    with pytest.raises((ValueError, IntegrityError)):
        report_store.write_report(
            corpus, draft(run, [one], [], [left_out(one.ref, NotAnalysedReason.NO_MATCH)])
        )


def test_the_database_refuses_what_slips_past_the_gate(
    corpus: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The constraints hold on their own: with the gate off, a made-up key still fails."""
    report_store.enqueue(corpus, BBL)
    run = report_store.claim(corpus)
    assert run is not None
    one = violation("1")
    monkeypatch.setattr(checks, "gate", lambda *args: [])

    with pytest.raises(IntegrityError) as error:
        report_store.write_report(corpus, draft(run, [one], [_made_up(one.ref, "AC 28-399.9")]))

    assert report_store.constraint_of(error.value) == "corrective_action_findings_code_section_fkey"


# The trace and the worker's status


def test_a_step_is_recorded_with_its_violation(corpus: Connection) -> None:
    run_id = report_store.enqueue(corpus, BBL)
    report_store.claim(corpus)
    step = RunStep(
        step="matcher",
        verdict="rejected",
        violation=violation("1").ref,
        attempt=2,
        raw_output='{"code_section": "AC 28-999.9"}',
        reason="section_not_in_corpus",
        prompt_hash="b" * 64,
    )

    report_store.record_step(corpus, run_id, step)

    row = corpus.execute(
        text(
            "SELECT source, violation_id, step, attempt, verdict, reason, raw_output"
            " FROM corrective_action_run_steps WHERE run_id = :id"
        ),
        {"id": run_id},
    ).one()
    assert tuple(row) == (
        "hpd",
        "1",
        "matcher",
        2,
        "rejected",
        "section_not_in_corpus",
        '{"code_section": "AC 28-999.9"}',
    )
    with pytest.raises(ValueError, match="not a code"):
        report_store.record_step(corpus, run_id, RunStep(step="Matcher step", verdict="info"))


def test_the_worker_says_how_it_is(connection: Connection) -> None:
    report_store.set_worker_status(
        connection, "agents-1", "setup_incomplete", reason="models_missing"
    )
    report_store.set_worker_status(
        connection,
        "agents-1",
        "ready",
        model="ollama/qwen3.5:9b-q4_K_M",
        corpus_version=1,
        rubric_version="rubric-v1+0123456789ab",
    )

    row = connection.execute(
        text(
            "SELECT state, reason, corpus_version, rubric_version FROM agents_worker_status"
            " WHERE worker = 'agents-1'"
        )
    ).one()
    assert tuple(row) == ("ready", None, 1, "rubric-v1+0123456789ab")
    with pytest.raises(ValueError, match="not a code"):
        report_store.set_worker_status(
            connection, "agents-1", "setup_incomplete", reason="No models"
        )


# The models and the database list the same codes


def _check(connection: Connection, name: str) -> str:
    return str(
        scalar(
            connection,
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n",
            n=name,
        )
    )


def test_the_reasons_are_the_databases(connection: Connection) -> None:
    definition = _check(connection, "corrective_action_inputs_reason_check")
    listed = set(re.findall(r"'([a-z_]+)'::text", definition)) - {"not_analysed"}
    assert listed == {reason.value for reason in NotAnalysedReason}


def test_the_criteria_are_the_databases(connection: Connection) -> None:
    definition = _check(connection, "corrective_action_finding_reviews_criteria_check")
    assert set(re.findall(r"'(R[0-9])'", definition)) == set(CRITERIA)


def test_the_match_methods_are_the_databases(connection: Connection) -> None:
    definition = _check(connection, "corrective_action_findings_match_method_check")
    assert set(re.findall(r"'([a-z]+)'::text", definition)) == {m.value for m in MatchMethod}
