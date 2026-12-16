"""The judge: a second, larger local model's advice on each drafted finding.

Deck, module 4: "LLM-as-judge for the subjective part, with a different and larger
model". The judge reads one finding at a time (the violation, the cited section, the
evidence and the corrective action) and names the rubric's criteria it thinks the
finding fails (docs/track6/rubric-v1.md). Its answer is a ``JudgeAnswer``: criteria codes
only, never text, so nothing the judge writes reaches a report or a reviewer as prose.

The judge advises; it decides nothing. It never changes a finding, never leaves one out
and never writes a review: the reviewer sees its advice beside the finding and decides.
A finding it cannot judge says why in a code (``NotJudgedReason``), and the report is
written all the same.

The judge's crew is built from the settings with the judge as the chat model
(``ModelSettings.judge_settings``), through the same factory and the same guardrail loop
as the matcher and the drafter: thinking off, a seed, structured output, at most
``MAX_ATTEMPTS`` attempts, every attempt in the run's trace (step ``judge``).
"""

import time
from typing import Final

from crewai import CrewOutput, Task

from agents import checks
from agents.crews.drafter import WINDOW_CHARS
from agents.crews.guardrails import Ask, Clock, Record, attempt_seed, guarded
from agents.crews.matcher import violation_text
from agents.llm import chat_model, kickoff, local_agent, local_crew
from agents.models import Criterion, Finding, JudgeAnswer, Violation
from agents.prompts import (
    JUDGE_BACKSTORY,
    JUDGE_EXPECTED,
    JUDGE_GOAL,
    JUDGE_ROLE,
    JUDGE_TASK,
    retry_note,
)
from agents.settings import ModelSettings

# The criteria in the rubric's order, for a stable answer whatever order the model used.
ORDER: Final[dict[str, int]] = {"R1": 0, "R2": 1, "R3": 2, "R4": 3}


def excerpt(section_text: str, evidence: str) -> str:
    """The part of the section the judge reads: all of it when short, else
    ``WINDOW_CHARS`` around the evidence, which is in the section word for word."""
    if len(section_text) <= WINDOW_CHARS:
        return section_text
    at = section_text.find(evidence)
    start = 0 if at < 0 else max(0, at - WINDOW_CHARS // 4)
    start = min(start, len(section_text) - WINDOW_CHARS)
    prefix = "[...] " if start else ""
    return prefix + section_text[start : start + WINDOW_CHARS] + " [...]"


def prompt(violation: Violation, finding: Finding) -> str:
    citation = finding.citation
    return JUDGE_TASK.format(
        source=violation.source,
        violation_id=violation.violation_id,
        violation_text=violation_text(violation),
        key=citation.code_section,
        title=citation.section_title,
        section_text=excerpt(citation.section_text, finding.evidence),
        evidence=finding.evidence,
        corrective_action=finding.corrective_action,
    )


def concerns(answer: JudgeAnswer) -> tuple[Criterion, ...]:
    """The answer's criteria, each once, in the rubric's order."""
    return tuple(sorted(set(answer.concerns), key=ORDER.__getitem__))


def judge(
    settings: ModelSettings,
    violation: Violation,
    finding: Finding,
    *,
    seed: int,
    model: str,
    record: Record,
    deadline: float | None = None,
    clock: Clock = time.monotonic,
) -> tuple[Criterion, ...] | None:
    """The criteria ``finding`` fails in the judge's view (empty: none), or None once every
    attempt is refused or ``deadline`` passes. A failed call raises ``ModelCallError``."""
    judging = settings.judge_settings
    text = prompt(violation, finding)

    def ask(attempt: int, refusal: checks.Refusal | None) -> Ask:
        full = text + retry_note(refusal)

        def send() -> CrewOutput:
            agent = local_agent(
                role=JUDGE_ROLE,
                goal=JUDGE_GOAL,
                backstory=JUDGE_BACKSTORY,
                llm=chat_model(judging, seed=attempt_seed(seed, attempt)),
            )
            task = Task(
                description=full,
                expected_output=JUDGE_EXPECTED,
                agent=agent,
                output_pydantic=JudgeAnswer,
            )
            return kickoff(local_crew(agents=[agent], tasks=[task], settings=judging))

        return Ask(prompt=full, send=send)

    def check(output: CrewOutput) -> tuple[Criterion, ...]:
        return concerns(checks.structured(output, JudgeAnswer))

    return guarded(
        step="judge",
        violation=finding.violation,
        model=model,
        ask=ask,
        check=check,
        record=record,
        deadline=deadline,
        clock=clock,
    )
