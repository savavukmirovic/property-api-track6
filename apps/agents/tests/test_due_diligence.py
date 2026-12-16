"""The flow on a lot with four violations: what a model may and may not get into a
report (D3, D5). The fake answers the crews in order: the drafter for hpd 1001, then the
matcher and the drafter for dob_now 2002 (tests/flow_rig.py)."""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from agents.checks import Refusal
from agents.crews.guardrails import ModelCallError
from agents.flows.due_diligence import BEST_SEARCH_SCORE, RunFailedError, confidence, run_report
from agents.prompts import RUBRIC_VERSION
from agents.report_store import RunStep
from agents.retrieval import Hit
from agents.settings import Settings, WorkerSettings
from tests.fake_ollama import FakeOllama
from tests.flow_rig import (
    DRAFT_301,
    DRAFT_2005,
    HPD_CLOSED,
    MATCH_301,
    FakeApi,
    Trace,
    answer,
    job,
    lot,
    queued_run,
    worker_settings,
)

MADE_UP = "AC 28-399.9"


@pytest.fixture
def settings(fake: FakeOllama, loader_db: Settings, loader_engine: Engine) -> WorkerSettings:
    lot(loader_engine)
    found = worker_settings(fake, loader_db)
    fake.pull_pinned(found.agents_llm_model, found.agents_embed_model)
    return found


@pytest.fixture
def connection(loader_engine: Engine) -> Iterator[Connection]:
    with loader_engine.connect() as connection:
        yield connection


def answers(fake: FakeOllama, *bodies: object) -> None:
    for body in bodies:
        fake.reply("/v1/chat/completions", answer(body))


def report(
    loader_engine: Engine,
    connection: Connection,
    settings: WorkerSettings,
    *,
    api: FakeApi | None = None,
    clock: Any = None,
    trace: Trace | None = None,
) -> tuple[int, Trace]:
    run = queued_run(loader_engine)
    trace = trace or Trace()
    report_id = run_report(
        job(run, settings, connection, (api or FakeApi()).client(), trace, clock)
    )
    connection.commit()
    return report_id, trace


def outcomes(
    connection: Connection, report_id: int
) -> dict[str, tuple[str, str | None, str | None]]:
    rows = connection.execute(
        text(
            "SELECT source || ':' || violation_id, outcome, reason, detail"
            " FROM corrective_action_inputs WHERE report_id = :id"
        ),
        {"id": report_id},
    )
    return {ref: (outcome, reason, detail) for ref, outcome, reason, detail in rows}


def findings(connection: Connection, report_id: int) -> dict[str, dict[str, Any]]:
    rows = connection.execute(
        text(
            "SELECT source || ':' || violation_id AS ref, row_to_json(f) AS row"
            " FROM corrective_action_findings AS f WHERE report_id = :id"
        ),
        {"id": report_id},
    )
    return {ref: row for ref, row in rows}


def stored_report(connection: Connection, report_id: int) -> str:
    """Everything the report holds, as JSON: what the API could ever serve."""
    return json.dumps(
        connection.execute(
            text(
                """
                SELECT json_build_object(
                    'report', (SELECT row_to_json(r) FROM corrective_action_reports AS r
                               WHERE id = :id),
                    'inputs', (SELECT json_agg(i) FROM corrective_action_inputs AS i
                               WHERE report_id = :id),
                    'findings', (SELECT json_agg(f) FROM corrective_action_findings AS f
                                 WHERE report_id = :id))
                """
            ),
            {"id": report_id},
        ).scalar_one()
    )


def refusals(trace: Trace, step: str) -> list[str | None]:
    return [s.reason for s in trace.steps if s.step == step and s.verdict == "rejected"]


def test_a_report_holds_a_finding_or_a_reason_for_each_violation(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301)

    report_id, trace = report(loader_engine, connection, settings)

    assert outcomes(connection, report_id) == {
        "hpd:1001": ("finding", None, None),
        "ecb:3003": ("not_analysed", "law_not_in_corpus", "ac27_other"),
        "hpd:1004": ("not_analysed", "closed", None),
        "dob_now:2002": ("finding", None, None),
    }
    found = findings(connection, report_id)
    declared, matched = found["hpd:1001"], found["dob_now:2002"]
    assert (declared["code_section"], declared["match_method"], declared["confidence"]) == (
        "AC 27-2005",
        "declared",
        1.0,
    )
    assert declared["evidence"] == DRAFT_2005["evidence"]
    assert (matched["code_section"], matched["match_method"]) == ("AC 28-301.1", "agent")
    assert 0 < matched["confidence"] <= 1
    assert matched["source_url"].startswith("https://")
    row = connection.execute(
        text(
            "SELECT model, rubric_version, violations_as_of FROM corrective_action_reports"
            " WHERE id = :id"
        ),
        {"id": report_id},
    ).one()
    assert row.model.startswith(f"ollama/{settings.agents_llm_model}@sha256:")
    assert row.rubric_version == RUBRIC_VERSION
    assert set(row.violations_as_of) == {"dob_bis", "dob_now", "ecb", "hpd"}
    assert trace.progress == [(0, 2), (1, 2), (2, 2)]
    assert len(fake.calls("/v1/chat/completions")) == 3


def test_no_transaction_is_open_while_a_model_answers(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    """A transaction held across the model calls would pin the run's reads for minutes
    and date the report when the run first read the corpus."""
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301)
    trace = Trace()
    made = job(queued_run(loader_engine), settings, connection, FakeApi().client(), trace)
    open_at: list[tuple[str, bool]] = []

    def record(step: RunStep) -> None:
        open_at.append((step.step, connection.in_transaction()))
        trace.steps.append(step)

    made.record = record

    run_report(made)
    connection.commit()

    assert open_at == [
        ("route", False),
        ("drafter", False),
        ("matcher", False),
        ("drafter", False),
    ]


def test_a_made_up_section_is_refused_and_only_the_valid_answer_is_written(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, {"code_section": MADE_UP}, MATCH_301, DRAFT_301)

    report_id, trace = report(loader_engine, connection, settings)

    assert findings(connection, report_id)["dob_now:2002"]["code_section"] == "AC 28-301.1"
    assert MADE_UP not in stored_report(connection, report_id)
    assert refusals(trace, "matcher") == [Refusal.NOT_A_CANDIDATE.value]
    [refused] = [s for s in trace.steps if s.verdict == "rejected"]
    assert MADE_UP in (refused.raw_output or "")


@pytest.mark.parametrize(
    ("bad", "refusal"),
    [
        (
            {
                "evidence": DRAFT_2005["evidence"],
                "corrective_action": f"Also comply with {MADE_UP}.",
            },
            Refusal.UNKNOWN_REFERENCE,
        ),
        (
            {
                "evidence": "The landlord must fix everything that is broken in the hall.",
                "corrective_action": "Repair it.",
            },
            Refusal.EVIDENCE_NOT_VERBATIM,
        ),
        (
            {"evidence": "Duties of owner.", "corrective_action": "Repair it."},
            Refusal.EVIDENCE_TOO_SHORT,
        ),
        ({"evidence": DRAFT_2005["evidence"], "corrective_action": "  "}, Refusal.EMPTY_FIELD),
        (DRAFT_2005 | {"violation_id": "3003"}, Refusal.NO_STRUCTURED_OUTPUT),
        ("I would repair the plaster.", Refusal.NO_STRUCTURED_OUTPUT),
    ],
    ids=[
        "made-up reference",
        "paraphrased evidence",
        "short evidence",
        "blank action",
        "names a violation",
        "prose",
    ],
)
def test_a_refused_draft_is_asked_again(
    loader_engine: Engine,
    connection: Connection,
    settings: WorkerSettings,
    fake: FakeOllama,
    bad: object,
    refusal: Refusal,
) -> None:
    answers(fake, bad, DRAFT_2005, MATCH_301, DRAFT_301)

    report_id, trace = report(loader_engine, connection, settings)

    assert outcomes(connection, report_id)["hpd:1001"] == ("finding", None, None)
    assert refusals(trace, "drafter") == [refusal.value]
    assert (
        findings(connection, report_id)["hpd:1001"]["corrective_action"]
        == (DRAFT_2005["corrective_action"])
    )


@pytest.mark.parametrize(
    ("bad", "refusal"),
    [
        ({"code_section": MADE_UP}, Refusal.NOT_A_CANDIDATE),
        ("The building is unsafe.", Refusal.NO_STRUCTURED_OUTPUT),
    ],
    ids=["made-up section", "prose"],
)
def test_three_refused_answers_leave_the_violation_out(
    loader_engine: Engine,
    connection: Connection,
    settings: WorkerSettings,
    fake: FakeOllama,
    bad: object,
    refusal: Refusal,
) -> None:
    answers(fake, DRAFT_2005, bad, bad, bad)

    report_id, trace = report(loader_engine, connection, settings)

    assert outcomes(connection, report_id)["dob_now:2002"] == (
        "not_analysed",
        "guardrail_failed",
        None,
    )
    assert refusals(trace, "matcher") == [refusal.value] * 3
    assert "dob_now:2002" not in findings(connection, report_id)
    assert MADE_UP not in stored_report(connection, report_id)
    attempts = [s.attempt for s in trace.steps if s.step == "matcher"]
    assert attempts == [1, 2, 3]
    seeds = [c.body["seed"] for c in fake.calls("/v1/chat/completions")[1:]]
    assert len(set(seeds)) == 3  # a retry is not the same call again


def test_the_matcher_may_choose_none(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, {"code_section": None})

    report_id, _ = report(loader_engine, connection, settings)

    assert outcomes(connection, report_id)["dob_now:2002"] == ("not_analysed", "no_match", None)


def test_over_the_cap_a_violation_is_left_out(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005)

    report_id, _ = report(
        loader_engine, connection, settings.model_copy(update={"agents_max_violations": 1})
    )

    assert outcomes(connection, report_id)["dob_now:2002"] == ("not_analysed", "cap", None)
    assert len(fake.calls("/v1/chat/completions")) == 1


def test_past_the_reports_budget_a_violation_is_left_out(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005)
    trace = Trace()

    def clock() -> float:
        # An hour and more passes once the first violation is done.
        return 10_000.0 if (1, 2) in trace.progress else 0.0

    report_id, _ = report(loader_engine, connection, settings, clock=clock, trace=trace)

    assert outcomes(connection, report_id)["dob_now:2002"] == ("not_analysed", "budget", None)


def test_the_guardrail_reads_its_deadline_on_the_flows_clock(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301)

    # A clock far behind time.monotonic(): every deadline the flow sets on it lies in
    # time.monotonic()'s past, so reading one on the wrong clock leaves both out.
    report_id, _ = report(loader_engine, connection, settings, clock=lambda: -1e9)

    assert outcomes(connection, report_id)["hpd:1001"] == ("finding", None, None)
    assert outcomes(connection, report_id)["dob_now:2002"] == ("finding", None, None)


def test_a_failed_model_call_fails_the_run(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    fake.reply("/v1/chat/completions", {"error": "model runner crashed"}, status=500)

    with pytest.raises(ModelCallError):
        report(loader_engine, connection, settings)


@pytest.mark.parametrize(
    ("api", "code"),
    [
        (FakeApi(status=404), "lot_not_fetched"),
        (FakeApi(status=503), "api_unavailable"),
        (FakeApi(records=[HPD_CLOSED]), "nothing_to_analyse"),
    ],
    ids=["never fetched", "down", "only closed"],
)
def test_the_run_fails_with_a_code_when_the_lot_cannot_be_read(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, api: FakeApi, code: str
) -> None:
    with pytest.raises(RunFailedError) as failed:
        report(loader_engine, connection, settings, api=api)

    assert failed.value.code == code


def test_the_confidence_of_a_match_is_its_share_of_the_search() -> None:
    def hit(score: float) -> Hit:
        return Hit("AC 28-301.1", "t", 1, 1, score, {}, 1, "s")

    assert confidence(hit(BEST_SEARCH_SCORE)) == 1.0
    assert confidence(hit(BEST_SEARCH_SCORE / 2)) == 0.5
    assert confidence(hit(BEST_SEARCH_SCORE * 3)) == 1.0
