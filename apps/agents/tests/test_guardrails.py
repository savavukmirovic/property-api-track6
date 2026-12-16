"""The guardrail loop's deadline is read on the clock it is given, the one the flow
measured it on."""

from crewai import CrewOutput

from agents.checks import Refusal
from agents.crews.guardrails import Ask, guarded
from agents.models import ViolationRef
from agents.report_store import RunStep

REF = ViolationRef(source="hpd", violation_id="1001")


def run(deadline: float, now: float) -> tuple[object, list[int]]:
    asked: list[int] = []
    steps: list[RunStep] = []

    def ask(attempt: int, refusal: Refusal | None) -> Ask:
        asked.append(attempt)
        return Ask(prompt="p", send=lambda: CrewOutput(raw="ok", tasks_output=[]))

    found = guarded(
        step="drafter",
        violation=REF,
        model="m",
        ask=ask,
        check=lambda output: output.raw,
        record=steps.append,
        deadline=deadline,
        clock=lambda: now,
    )
    return found, asked


def test_before_the_deadline_on_the_given_clock_the_model_is_asked() -> None:
    # time.monotonic() is far past 10 on any machine up for a while; the clock is not.
    assert run(deadline=10.0, now=0.0) == ("ok", [1])


def test_past_the_deadline_on_the_given_clock_nothing_is_asked() -> None:
    # time.monotonic() is far before 1e12; the clock says the deadline is gone.
    assert run(deadline=1e12, now=2e12) == (None, [])
