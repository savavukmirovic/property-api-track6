"""The prompts, as constants: what each agent is told, and nothing else.

They name the rubric's criteria (docs/track6/rubric-v1.md), the ones a reviewer judges a
finding by:

- R1: the section applies to the violation;
- R2: the evidence is a verbatim quote that supports R1;
- R3: the corrective action is concrete and within what the section requires;
- R4: no claim goes beyond the cited section.

``RUBRIC_VERSION`` is the rubric document's version and a hash of every constant here,
so a report says exactly which prompts wrote it. A retry adds one fixed line per refusal
(``RETRY_NOTES``), never the refused answer.
"""

import hashlib
from typing import Final

from agents.checks import MIN_EVIDENCE_WORDS, Refusal

RUBRIC_DOCUMENT: Final = "rubric-v1"

MATCHER_ROLE: Final = "NYC code section matcher"
MATCHER_GOAL: Final = (
    "Choose the one candidate section of the New York City Administrative Code that the "
    "violation breaks, or none."
)
MATCHER_BACKSTORY: Final = (
    "You read housing and building violations and the code sections they may break. You "
    "choose only from the candidates you are given, and you choose none when no candidate "
    "applies (rubric R1: the section must apply to the violation)."
)
MATCHER_TASK: Final = """A violation was issued for a building in New York City.

Violation ({source}, {violation_id}):
{violation_text}

Candidate sections, from a search of the code:
{candidates}

Answer with the key of the one candidate whose requirement this violation breaks,
written exactly as listed, or null if none of them applies. Never answer a section that
is not listed."""
MATCHER_EXPECTED: Final = "The key of one listed candidate, or null."

DRAFTER_ROLE: Final = "Corrective action drafter"
DRAFTER_GOAL: Final = (
    "Quote the code section's own words and write what the owner must do to comply."
)
DRAFTER_BACKSTORY: Final = (
    "You write corrective actions for building owners from the text of one code section. "
    "R2: your evidence is copied word for word from the section. R3: the action is concrete "
    "and within what the section requires. R4: you claim nothing the section does not say."
)
DRAFTER_TASK: Final = (
    """A violation was issued for a building in New York City. It breaks this section.

Violation ({source}, {violation_id}):
{violation_text}

Section {key}: {title}
{section_text}

Write two things:
- evidence: at least """
    + str(MIN_EVIDENCE_WORDS)
    + """ consecutive words copied exactly from the section text above, which show
  what the section requires of the owner. Copy, never paraphrase.
- corrective_action: what the owner must do to comply, in one to three plain sentences,
  within what this section requires. Name no other section unless the text above names
  it."""
)
DRAFTER_EXPECTED: Final = "The evidence quoted from the section, and the corrective action."

RETRY_NOTES: Final[dict[Refusal, str]] = {
    Refusal.NO_STRUCTURED_OUTPUT: "Your last answer did not follow the answer's structure.",
    Refusal.NOT_A_CANDIDATE: "Your last answer named a section that is not a candidate.",
    Refusal.EMPTY_FIELD: "Your last answer left a field empty.",
    Refusal.EVIDENCE_TOO_SHORT: (
        f"Your last evidence was shorter than {MIN_EVIDENCE_WORDS} words of the section."
    ),
    Refusal.EVIDENCE_NOT_VERBATIM: (
        "Your last evidence was not copied exactly from the section text."
    ),
    Refusal.UNKNOWN_REFERENCE: (
        "Your last corrective action named a section that is neither this one nor one its "
        "text names."
    ),
}
RETRY_NOTE: Final = "Your last answer was refused."


def retry_note(refusal: Refusal | None) -> str:
    """The line a retry adds for ``refusal``; empty on a first attempt."""
    if refusal is None:
        return ""
    return "\n\n" + RETRY_NOTES.get(refusal, RETRY_NOTE) + " Answer again."


def _hash() -> str:
    parts = [
        MATCHER_ROLE,
        MATCHER_GOAL,
        MATCHER_BACKSTORY,
        MATCHER_TASK,
        MATCHER_EXPECTED,
        DRAFTER_ROLE,
        DRAFTER_GOAL,
        DRAFTER_BACKSTORY,
        DRAFTER_TASK,
        DRAFTER_EXPECTED,
        RETRY_NOTE,
        *(f"{refusal.value}={note}" for refusal, note in sorted(RETRY_NOTES.items())),
    ]
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:12]


RUBRIC_VERSION: Final = f"{RUBRIC_DOCUMENT}+{_hash()}"


def prompt_hash(text: str) -> str:
    """The sha256 of a prompt as sent, for the trace."""
    return hashlib.sha256(text.encode()).hexdigest()
