"""The prompts are constants, and the rubric version names them (agents/prompts.py)."""

import re
from dataclasses import replace
from datetime import date

from agents import prompts
from agents.checks import Refusal, StoredSection
from agents.crews import drafter, matcher
from agents.models import Violation
from agents.retrieval import Hit


def test_the_rubric_version_is_the_document_and_the_prompts_hash() -> None:
    assert re.fullmatch(r"rubric-v1\+[0-9a-f]{12}", prompts.RUBRIC_VERSION)


def test_the_prompts_name_the_criteria() -> None:
    assert "R1" in prompts.MATCHER_BACKSTORY
    for criterion in ("R2", "R3", "R4"):
        assert criterion in prompts.DRAFTER_BACKSTORY


def test_a_retry_adds_a_fixed_line_only() -> None:
    assert prompts.retry_note(None) == ""
    for refusal in Refusal:
        note = prompts.retry_note(refusal)
        assert note.startswith("\n\nYour last")
        assert note.endswith("Answer again.")


VIOLATION = Violation(
    source="dob_now",
    violation_id="2002",
    violation_type="FAILURE TO MAINTAIN",
    description="Failure to maintain {the building}",
)


def test_the_matcher_lists_the_candidates_and_the_violation() -> None:
    hits = [
        Hit("AC 28-301.1", "Owner's responsibilities", 1, 1, 0.03, {}, 1, "All  buildings\n shall")
    ]
    text = matcher.prompt(VIOLATION, hits)
    assert "- AC 28-301.1: Owner's responsibilities\n  All buildings shall" in text
    assert "Failure to maintain {the building}" in text  # braces stay as they are
    assert "Type: FAILURE TO MAINTAIN" in text


SECTION = StoredSection(
    key="AC 27-2115",
    title="Civil penalties",
    text="x" * 100,
    page_start=1,
    page_breaks=(),
    edition="2024",
    url="https://example.gov/hmc.pdf",
    as_of=date(2026, 1, 1),
    in_force=True,
)


def test_a_short_section_is_given_whole() -> None:
    assert drafter.window(SECTION) == SECTION.text


def test_a_long_section_is_given_around_the_best_chunk() -> None:
    body = "a " * 10_000 + "THE PLACE OF THE BEST CHUNK " + "b " * 10_000
    long = replace(SECTION, text=body)
    window = drafter.window(long, "THE PLACE OF THE BEST CHUNK")
    assert "THE PLACE OF THE BEST CHUNK" in window
    assert len(window) <= drafter.WINDOW_CHARS + len("[...] ") + len(" [...]")
    assert window.startswith("[...] ")


def test_a_long_declared_section_is_given_from_its_start() -> None:
    long = replace(SECTION, text="START " + "z " * 20_000)
    window = drafter.window(long)
    assert window.startswith("START")
    assert window.endswith(" [...]")
