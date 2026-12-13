"""The matcher: for a violation that names no stored section, choose one of the search's
candidates, or none.

The candidates go into the task's text, never through a tool call. The answer is a
``SectionMatch``: a key from the list, or null. Checks 8 (a structured answer) and 3 (one
of the candidates) hold it; a refused answer is asked again (``guardrails``).
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from crewai import CrewOutput, Task

from agents import checks
from agents.crews.guardrails import Ask, Clock, Record, attempt_seed, guarded
from agents.llm import chat_model, kickoff, local_agent, local_crew
from agents.models import SectionMatch, Violation
from agents.prompts import (
    MATCHER_BACKSTORY,
    MATCHER_EXPECTED,
    MATCHER_GOAL,
    MATCHER_ROLE,
    MATCHER_TASK,
    retry_note,
)
from agents.retrieval import Hit
from agents.settings import ModelSettings

CANDIDATES: Final = 5
SNIPPET_CHARS: Final = 600


@dataclass(frozen=True, slots=True)
class Match:
    """What the matcher settled on: a candidate's key, none, or nothing it could stand by
    (every attempt refused)."""

    key: str | None
    refused: bool = False


def violation_text(violation: Violation) -> str:
    """The violation as a model reads it: what the source says, nothing of ours."""
    lines = []
    if violation.violation_class:
        lines.append(f"HPD class {violation.violation_class}")
    if violation.violation_type:
        lines.append(f"Type: {violation.violation_type}")
    if violation.description:
        lines.append(violation.description)
    lines.extend(violation.law_texts)
    return "\n".join(lines) or "(no description)"


def candidates_text(hits: Sequence[Hit]) -> str:
    return "\n".join(
        f"- {hit.key}: {hit.title}\n  {' '.join(hit.snippet.split())[:SNIPPET_CHARS]}"
        for hit in hits
    )


def prompt(violation: Violation, hits: Sequence[Hit]) -> str:
    return MATCHER_TASK.format(
        source=violation.source,
        violation_id=violation.violation_id,
        violation_text=violation_text(violation),
        candidates=candidates_text(hits),
    )


def match(
    settings: ModelSettings,
    violation: Violation,
    hits: Sequence[Hit],
    *,
    seed: int,
    model: str,
    record: Record,
    deadline: float | None = None,
    clock: Clock = time.monotonic,
) -> Match:
    """The matcher's choice among ``hits`` for ``violation``."""
    if not hits:
        return Match(key=None)
    keys = [hit.key for hit in hits]
    text = prompt(violation, hits)

    def ask(attempt: int, refusal: checks.Refusal | None) -> Ask:
        full = text + retry_note(refusal)

        def send() -> CrewOutput:
            agent = local_agent(
                role=MATCHER_ROLE,
                goal=MATCHER_GOAL,
                backstory=MATCHER_BACKSTORY,
                llm=chat_model(settings, seed=attempt_seed(seed, attempt)),
            )
            task = Task(
                description=full,
                expected_output=MATCHER_EXPECTED,
                agent=agent,
                output_pydantic=SectionMatch,
            )
            return kickoff(local_crew(agents=[agent], tasks=[task], settings=settings))

        return Ask(prompt=full, send=send)

    def check(output: CrewOutput) -> Match:
        answer = checks.structured(output, SectionMatch)
        return Match(key=checks.candidate(answer.code_section, keys))

    found = guarded(
        step="matcher",
        violation=violation.ref,
        model=model,
        ask=ask,
        check=check,
        record=record,
        deadline=deadline,
        clock=clock,
    )
    return found if found is not None else Match(key=None, refused=True)
