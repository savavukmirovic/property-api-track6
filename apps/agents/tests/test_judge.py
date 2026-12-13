"""The judge: a second model's advice on each finding, as codes, never as text, and never
in the way of the report (agents/crews/judge.py, the flow's ``judge`` step).

The lot is tests/flow_rig.py's: the drafter for hpd 1001, then the matcher and the drafter
for dob_now 2002, and with the judge on, the judge for those two findings, in that order.
"""

import time
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Connection, Engine, text

from agents.crews import judge
from agents.crews.drafter import WINDOW_CHARS
from agents.models import (
    Citation,
    Finding,
    FindingJudgement,
    JudgeAnswer,
    MatchMethod,
    NotJudgedReason,
    Violation,
    ViolationRef,
)
from agents.prompts import JUDGE_VERSION, RUBRIC_VERSION
from agents.settings import ModelSettings, Settings, WorkerSettings
from tests.fake_ollama import FakeOllama
from tests.flow_rig import DRAFT_301, DRAFT_2005, MATCH_301, Trace, lot, worker_settings
from tests.test_due_diligence import answers, outcomes, report, stored_report

JUDGE = "qwen3:14b-q4_K_M"
CHAT = "/v1/chat/completions"


@pytest.fixture
def settings(fake: FakeOllama, loader_db: Settings, loader_engine: Engine) -> WorkerSettings:
    lot(loader_engine)
    found = worker_settings(fake, loader_db, agents_judge_model=JUDGE)
    fake.pull_pinned(found.agents_llm_model, found.agents_embed_model, JUDGE)
    return found


@pytest.fixture
def connection(loader_engine: Engine) -> Iterator[Connection]:
    with loader_engine.connect() as connection:
        yield connection


def judgements(connection: Connection, report_id: int) -> dict[str, tuple[Any, ...]]:
    rows = connection.execute(
        text(
            """
            SELECT f.source || ':' || f.violation_id, j.outcome, j.concerns, j.reason, j.model,
                   j.judge_version
            FROM corrective_action_finding_judgements AS j
            JOIN corrective_action_findings AS f ON f.id = j.finding_id
            WHERE j.report_id = :id
            """
        ),
        {"id": report_id},
    )
    return {ref: tuple(rest) for ref, *rest in rows}


def judge_calls(fake: FakeOllama) -> list[Any]:
    return [call for call in fake.calls(CHAT) if call.body["model"] == JUDGE]


def test_the_judge_names_criteria_and_the_report_keeps_them_as_codes(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(
        fake, DRAFT_2005, MATCH_301, DRAFT_301, {"concerns": ["R4", "R3", "R4"]}, {"concerns": []}
    )

    report_id, trace = report(loader_engine, connection, settings)

    found = judgements(connection, report_id)
    assert found["hpd:1001"][:3] == ("judged", ["R3", "R4"], None)
    assert found["dob_now:2002"][:3] == ("judged", [], None)
    model, version = found["hpd:1001"][3:]
    assert model.startswith(f"ollama/{JUDGE}@sha256:")
    assert version == JUDGE_VERSION
    assert [s.verdict for s in trace.steps if s.step == "judge"] == ["accepted", "accepted"]
    assert len(judge_calls(fake)) == 2


def test_the_judge_changes_nothing_in_the_findings(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301, {"concerns": ["R1"]}, {"concerns": ["R1"]})

    report_id, _ = report(loader_engine, connection, settings)

    assert outcomes(connection, report_id)["hpd:1001"] == ("finding", None, None)
    assert outcomes(connection, report_id)["dob_now:2002"] == ("finding", None, None)
    row = connection.execute(
        text("SELECT rubric_version FROM corrective_action_reports WHERE id = :id"),
        {"id": report_id},
    ).scalar_one()
    assert row == RUBRIC_VERSION  # the judge's prompt is not the report's rubric


def test_the_chat_model_leaves_memory_before_the_judge_and_the_judge_after(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301, {"concerns": []}, {"concerns": []})

    report(loader_engine, connection, settings)

    unloaded = [call.body["model"] for call in fake.calls("/api/generate")]
    assert unloaded == [settings.agents_llm_model, JUDGE]
    paths = [request.path for request in fake.requests]
    first_judge = next(
        i for i, r in enumerate(fake.requests) if r.body and r.body.get("model") == JUDGE
    )
    assert "/api/generate" in paths[:first_judge]


def test_a_refused_judge_leaves_the_finding_unjudged_and_the_report_written(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    prose = "This finding looks fine to me."
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301, prose, prose, prose, {"concerns": ["R2"]})

    report_id, trace = report(loader_engine, connection, settings)

    found = judgements(connection, report_id)
    assert found["hpd:1001"][:3] == ("not_judged", [], "guardrail_failed")
    assert found["dob_now:2002"][:3] == ("judged", ["R2"], None)
    refused = [s.reason for s in trace.steps if s.step == "judge" and s.verdict == "rejected"]
    assert refused == ["no_structured_output"] * 3
    assert prose not in stored_report(connection, report_id)


def test_a_criterion_outside_the_rubric_is_asked_again(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(
        fake,
        DRAFT_2005,
        MATCH_301,
        DRAFT_301,
        {"concerns": ["R9"]},
        {"concerns": ["R1"]},
        {"concerns": []},
    )

    report_id, _ = report(loader_engine, connection, settings)

    assert judgements(connection, report_id)["hpd:1001"][:3] == ("judged", ["R1"], None)


def test_a_judge_not_on_disk_is_named_and_the_report_written(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    del fake.models[JUDGE]
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301)

    report_id, trace = report(loader_engine, connection, settings)

    found = judgements(connection, report_id)
    assert {ref: row[:3] for ref, row in found.items()} == {
        "hpd:1001": ("not_judged", [], "judge_unavailable"),
        "dob_now:2002": ("not_judged", [], "judge_unavailable"),
    }
    assert judge_calls(fake) == []
    assert [s.reason for s in trace.steps if s.step == "judge"] == ["model_missing"]


def test_a_failed_judge_call_does_not_fail_the_run(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301)
    fake.reply(CHAT, {"error": "model runner crashed"}, status=500)

    report_id, trace = report(loader_engine, connection, settings)

    found = judgements(connection, report_id)
    assert found["hpd:1001"][2] == "judge_unavailable"
    assert found["dob_now:2002"][2] == "judge_unavailable"
    assert len(judge_calls(fake)) == 1  # no call after the one that failed
    assert next(s.verdict for s in trace.steps if s.step == "judge") == "error"
    status = connection.execute(
        text("SELECT status FROM corrective_action_runs ORDER BY id DESC LIMIT 1")
    ).scalar_one()
    assert status == "succeeded"


def test_the_judge_reads_its_deadline_on_the_flows_clock(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301, {"concerns": []}, {"concerns": []})

    # Far behind time.monotonic(): read on the wrong clock, every deadline is past.
    report_id, _ = report(loader_engine, connection, settings, clock=lambda: -1e9)

    found = judgements(connection, report_id)
    assert found["hpd:1001"][:3] == ("judged", [], None)
    assert found["dob_now:2002"][:3] == ("judged", [], None)


def test_past_the_judges_budget_a_finding_is_not_judged(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301, {"concerns": []})
    trace = Trace()

    def clock() -> float:
        # The first finding is judged in time; the judge's budget is gone after it.
        late = any(s.step == "judge" for s in trace.steps)
        return time.monotonic() + (1_000_000.0 if late else 0.0)

    report_id, _ = report(loader_engine, connection, settings, clock=clock, trace=trace)

    found = judgements(connection, report_id)
    assert found["hpd:1001"][:3] == ("judged", [], None)
    assert found["dob_now:2002"][:3] == ("not_judged", [], "budget")


def test_with_the_judge_off_no_judgement_is_written(
    loader_engine: Engine, connection: Connection, settings: WorkerSettings, fake: FakeOllama
) -> None:
    answers(fake, DRAFT_2005, MATCH_301, DRAFT_301)

    report_id, _ = report(
        loader_engine, connection, settings.model_copy(update={"agents_judge_model": ""})
    )

    assert judgements(connection, report_id) == {}
    assert judge_calls(fake) == []
    assert fake.calls("/api/generate") == []


# The models and the prompt

REF = ViolationRef(source="hpd", violation_id="1001")
MODEL = f"ollama/{JUDGE}@sha256:" + "a" * 64
VIOLATION = Violation(source="hpd", violation_id="1001", description="REPAIR THE PLASTER")
SECTION_TEXT = "Duties of owner. The owner shall keep the premises in repair. " * 3


def finding(
    section_text: str = SECTION_TEXT, evidence: str = "The owner shall keep the premises in repair."
) -> Finding:
    return Finding(
        violation=REF,
        citation=Citation(
            code_section="AC 27-2005",
            section_title="Duties of owner",
            section_text=section_text,
            edition="2024",
            page=3,
            source_url="https://example.gov/hmc.pdf",
            source_as_of=date(2026, 1, 1),
        ),
        evidence=evidence,
        corrective_action="Repair the plaster.",
        confidence=1,
        match_method=MatchMethod.DECLARED,
    )


def test_the_prompt_holds_the_finding_and_the_criteria() -> None:
    text_ = judge.prompt(VIOLATION, finding())

    for part in ("REPAIR THE PLASTER", "AC 27-2005: Duties of owner", "Repair the plaster."):
        assert part in text_
    for criterion in ("R1", "R2", "R3", "R4"):
        assert f"- {criterion}:" in text_


def test_a_long_section_is_given_around_the_evidence() -> None:
    long = "a " * 10_000 + "THE EVIDENCE OF THE FINDING IS HERE AND NOWHERE ELSE " + "b " * 10_000

    window = judge.excerpt(long, "THE EVIDENCE OF THE FINDING IS HERE AND NOWHERE ELSE")

    assert "THE EVIDENCE OF THE FINDING" in window
    assert len(window) <= WINDOW_CHARS + len("[...] ") + len(" [...]")


def test_concerns_are_each_once_in_the_rubrics_order() -> None:
    assert judge.concerns(JudgeAnswer(concerns=["R4", "R1", "R4"])) == ("R1", "R4")


def test_an_answer_outside_the_rubric_is_not_a_judge_answer() -> None:
    with pytest.raises(ValidationError):
        JudgeAnswer(concerns=["R5"])


def test_a_finding_not_judged_has_no_concerns() -> None:
    with pytest.raises(ValidationError):
        FindingJudgement(
            violation=REF,
            concerns=("R1",),
            not_judged=NotJudgedReason.BUDGET,
            model=MODEL,
            judge_version=JUDGE_VERSION,
        )


def test_the_judges_version_is_its_own() -> None:
    assert JUDGE_VERSION.startswith("judge-v1+")
    assert JUDGE_VERSION.split("+")[1] != RUBRIC_VERSION.split("+")[1]


def test_a_cloud_judge_is_refused() -> None:
    with pytest.raises(ValidationError):
        ModelSettings(_env_file=None, agents_judge_model="gpt-oss:120b-cloud")
    assert ModelSettings(_env_file=None, agents_judge_model="").agents_judge_model == ""
