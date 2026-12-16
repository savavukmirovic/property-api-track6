"""The drafter: for a violation and the section it breaks, quote the section and write
the corrective action.

The code gives the drafter its section; the drafter answers an ``ActionDraft`` only
(evidence and corrective action). A section can be long (AC 27-2115 runs to 54,000
characters), so the task carries a window of it: around the search's best chunk, or its
start for a declared section. The evidence is checked against the whole section.

Checks 8 (structured), 7 (nothing empty), 5 (the evidence is the section's own words,
and its page) and 6 (every section the action names is known) hold the answer; a
refused one is asked again (``guardrails``).
"""

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final

from crewai import CrewOutput, Task

from agents import checks
from agents.checks import Quote, StoredSection
from agents.crews.guardrails import Ask, Clock, Record, attempt_seed, guarded
from agents.crews.matcher import violation_text
from agents.llm import chat_model, kickoff, local_agent, local_crew
from agents.models import ActionDraft, Violation
from agents.prompts import (
    DRAFTER_BACKSTORY,
    DRAFTER_EXPECTED,
    DRAFTER_GOAL,
    DRAFTER_ROLE,
    DRAFTER_TASK,
    retry_note,
)
from agents.settings import ModelSettings

# About 1,500 tokens of section text: the prompt stays near the bench's 2,500 tokens.
WINDOW_CHARS: Final = 6000
# How much of the best chunk is looked for in the section, to place the window.
ANCHOR_CHARS: Final = 80


@dataclass(frozen=True, slots=True)
class Draft:
    """An accepted answer: the evidence as the section's own words, and the action."""

    evidence: Quote
    corrective_action: str


def window(section: StoredSection, snippet: str | None = None) -> str:
    """The part of the section the drafter reads: all of it when short, else
    ``WINDOW_CHARS`` around ``snippet``'s place in it, or from its start."""
    text = section.text
    if len(text) <= WINDOW_CHARS:
        return text
    start = 0
    if snippet:
        anchor = " ".join(snippet.split())[:ANCHOR_CHARS]
        flat = " ".join(text.split())
        at = flat.find(anchor) if anchor else -1
        if at >= 0:
            # The place in the flattened text maps back closely enough for a window.
            ratio = at / max(len(flat), 1)
            start = max(0, int(ratio * len(text)) - WINDOW_CHARS // 4)
    start = min(start, len(text) - WINDOW_CHARS)
    return ("[...] " if start else "") + text[start : start + WINDOW_CHARS] + " [...]"


def prompt(violation: Violation, section: StoredSection, snippet: str | None) -> str:
    return DRAFTER_TASK.format(
        source=violation.source,
        violation_id=violation.violation_id,
        violation_text=violation_text(violation),
        key=section.key,
        title=section.title,
        section_text=window(section, snippet),
    )


def draft(
    settings: ModelSettings,
    violation: Violation,
    section: StoredSection,
    *,
    snippet: str | None,
    known: Callable[[Iterable[str]], set[str]],
    seed: int,
    model: str,
    record: Record,
    deadline: float | None = None,
    clock: Clock = time.monotonic,
) -> Draft | None:
    """The drafter's accepted answer for ``violation`` and ``section``; None when every
    attempt was refused or the deadline passed."""
    text = prompt(violation, section, snippet)

    def ask(attempt: int, refusal: checks.Refusal | None) -> Ask:
        full = text + retry_note(refusal)

        def send() -> CrewOutput:
            agent = local_agent(
                role=DRAFTER_ROLE,
                goal=DRAFTER_GOAL,
                backstory=DRAFTER_BACKSTORY,
                llm=chat_model(settings, seed=attempt_seed(seed, attempt)),
            )
            task = Task(
                description=full,
                expected_output=DRAFTER_EXPECTED,
                agent=agent,
                output_pydantic=ActionDraft,
            )
            return kickoff(local_crew(agents=[agent], tasks=[task], settings=settings))

        return Ask(prompt=full, send=send)

    def check(output: CrewOutput) -> Draft:
        answer = checks.structured(output, ActionDraft)
        checks.required(evidence=answer.evidence, corrective_action=answer.corrective_action)
        quoted = checks.quote(answer.evidence, section)
        checks.references(answer.corrective_action, section, known)
        return Draft(evidence=quoted, corrective_action=answer.corrective_action.strip())

    return guarded(
        step="drafter",
        violation=violation.ref,
        model=model,
        ask=ask,
        check=check,
        record=record,
        deadline=deadline,
        clock=clock,
    )
