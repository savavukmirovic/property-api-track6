"""The eight Layer-1 checks, each refusing what it must (agents/checks.py)."""

import re
from dataclasses import dataclass, replace
from datetime import date

import pytest
from pydantic import BaseModel

from agents import checks
from agents.checks import CheckError, Refusal, StoredSection
from agents.models import (
    CODE_PATTERN,
    ActionDraft,
    Finding,
    MatchMethod,
    ReportDraft,
    SectionMatch,
    Violation,
    ViolationRef,
)

FIRST_PAGE = (
    "\N{SECTION SIGN} 28-301.1 Owner\N{RIGHT SINGLE QUOTATION MARK}s responsibilities. All"
    " buildings and all parts thereof and\n"
)
SECOND_PAGE = (
    "all other structures shall be maintained in a safe condition, free of "
    "\N{LATIN SMALL LIGATURE FI}re hazards, as \N{SECTION SIGN} 28-302.1 requires."
)
SECTION = StoredSection(
    key="AC 28-301.1",
    title="Owner's responsibilities",
    text=FIRST_PAGE + SECOND_PAGE,
    page_start=4,
    page_breaks=(len(FIRST_PAGE),),
    edition="2022 Construction Codes",
    url="https://www.nyc.gov/assets/buildings/codes/title28.pdf",
    as_of=date(2026, 4, 17),
    in_force=True,
)
REPEALED = replace(SECTION, key="AC 28-303.1", in_force=False)
SECTIONS = {SECTION.key: SECTION, REPEALED.key: REPEALED}
EIGHT = "All buildings and all parts thereof and all"
HPD_1 = ViolationRef(source="hpd", violation_id="1")


def refused(error: pytest.ExceptionInfo[CheckError]) -> Refusal:
    return error.value.refusal


def nothing_known(keys: object) -> set[str]:
    return set()


# 1. The section is in the corpus under exactly its key, and in force.


def test_1_a_stored_section_is_cited() -> None:
    assert checks.cited_section("AC 28-301.1", SECTIONS) is SECTION


@pytest.mark.parametrize(
    ("key", "refusal"),
    [
        ("AC 28-999.9", Refusal.SECTION_NOT_IN_CORPUS),
        ("AC 28-301.1.9", Refusal.SECTION_NOT_IN_CORPUS),
        ("AC 28-301", Refusal.SECTION_NOT_IN_CORPUS),
        ("28-301.1", Refusal.SECTION_NOT_IN_CORPUS),
        ("AC 28-303.1", Refusal.SECTION_NOT_IN_FORCE),
    ],
    ids=["unknown", "child", "parent", "not a key", "repealed"],
)
def test_1_no_other_key_and_no_parent_fallback(key: str, refusal: Refusal) -> None:
    with pytest.raises(CheckError) as error:
        checks.cited_section(key, SECTIONS)
    assert refused(error) is refusal


# 2. The finding is for the violation being worked on, in the snapshot.


def test_2_the_violation_worked_on_passes() -> None:
    checks.own_violation(HPD_1, HPD_1, [HPD_1])


@pytest.mark.parametrize(
    ("ref", "snapshot"),
    [
        (ViolationRef(source="hpd", violation_id="2"), [HPD_1]),
        (ViolationRef(source="ecb", violation_id="1"), [HPD_1]),
        (HPD_1, [ViolationRef(source="hpd", violation_id="2")]),
    ],
    ids=["another violation", "the same id from another source", "not in the snapshot"],
)
def test_2_another_violation_is_refused(ref: ViolationRef, snapshot: list[ViolationRef]) -> None:
    with pytest.raises(CheckError) as error:
        checks.own_violation(ref, HPD_1, snapshot)
    assert refused(error) is Refusal.WRONG_VIOLATION


# 3. The matcher chose one of its candidates.

CANDIDATES = ["AC 28-301.1", "AC 28-302.1"]


@pytest.mark.parametrize(
    ("answer", "key"),
    [
        (None, None),
        ("AC 28-301.1", "AC 28-301.1"),
        ("28-301.1", "AC 28-301.1"),
        ("\N{SECTION SIGN} 28-302.1", "AC 28-302.1"),
    ],
)
def test_3_a_candidate_written_any_way_is_taken(answer: str | None, key: str | None) -> None:
    assert checks.candidate(answer, CANDIDATES) == key


@pytest.mark.parametrize(
    "answer", ["AC 28-305.1", "AC 28-301", "AC 28-301.1.2", "none of them", "AC 28-301.1, 28-302.1"]
)
def test_3_anything_else_is_refused(answer: str) -> None:
    with pytest.raises(CheckError) as error:
        checks.candidate(answer, CANDIDATES)
    assert refused(error) is Refusal.NOT_A_CANDIDATE


# 4. The drafter's section is the one it was given.


def test_4_the_routed_section_passes() -> None:
    checks.drafted_section("AC 28-301.1", "AC 28-301.1")


def test_4_another_section_is_refused() -> None:
    with pytest.raises(CheckError) as error:
        checks.drafted_section("AC 28-302.1", "AC 28-301.1")
    assert refused(error) is Refusal.WRONG_SECTION


# 5. The evidence is eight words of the cited text, verbatim; its page is where it starts.


def test_5_the_evidence_is_kept_as_the_sections_own_words() -> None:
    found = checks.quote("Owner's responsibilities. All buildings and all parts thereof", SECTION)
    assert found.text == (
        "Owner\N{RIGHT SINGLE QUOTATION MARK}s responsibilities. All buildings and all parts"
        " thereof"
    )
    assert (found.start, found.page) == (SECTION.text.index("Owner"), 4)


def test_5_the_evidence_may_run_over_a_page_break_and_starts_on_its_page() -> None:
    found = checks.quote("parts thereof and all other structures shall be", SECTION)
    assert found.text == "parts thereof and\nall other structures shall be"
    assert found.page == 4


def test_5_evidence_on_the_second_page_has_its_page() -> None:
    found = checks.quote("all other structures shall be maintained in a safe", SECTION)
    assert found.page == 5


def test_5_nfkc_dashes_and_whitespace_are_read_as_one() -> None:
    found = checks.quote(
        "safe   condition, free of fire hazards, as \N{SECTION SIGN} 28\N{EN DASH}302.1", SECTION
    )
    assert found.text == (
        "safe condition, free of \N{LATIN SMALL LIGATURE FI}re hazards, as \N{SECTION SIGN}"
        " 28-302.1"
    )


@pytest.mark.parametrize(
    ("evidence", "refusal"),
    [
        ("All buildings and all parts thereof and", Refusal.EVIDENCE_TOO_SHORT),
        ("", Refusal.EVIDENCE_TOO_SHORT),
        ("All buildings and all parts thereof shall be demolished", Refusal.EVIDENCE_NOT_VERBATIM),
        ("ALL BUILDINGS AND ALL PARTS THEREOF AND ALL", Refusal.EVIDENCE_NOT_VERBATIM),
        ("All buildings and all parts there of and all", Refusal.EVIDENCE_NOT_VERBATIM),
    ],
    ids=["seven words", "empty", "changed", "upper case", "split word"],
)
def test_5_short_or_changed_evidence_is_refused(evidence: str, refusal: Refusal) -> None:
    with pytest.raises(CheckError) as error:
        checks.quote(evidence, SECTION)
    assert refused(error) is refusal


def test_5_eight_words_are_enough() -> None:
    assert checks.quote(EIGHT, SECTION).text == "All buildings and all parts thereof and\nall"


# 6. Every section the action names is in the corpus or named by the cited section.


@pytest.mark.parametrize(
    "action",
    [
        "Repair the stairs.",
        "Comply with AC 28-301.1.",
        "Do what section 28-302.1 requires.",
    ],
    ids=["none", "the cited one", "one the section names"],
)
def test_6_references_the_section_backs_pass(action: str) -> None:
    checks.references(action, SECTION, nothing_known)


def test_6_a_reference_to_a_section_in_the_corpus_passes() -> None:
    checks.references("See \N{SECTION SIGN} 28-305.1.", SECTION, lambda keys: set(keys))


@pytest.mark.parametrize(
    "action",
    ["Comply with AC 28-999.9.", "File under BC 1008.1 as well.", "See 28-301.1 and 27-2099."],
)
def test_6_an_unknown_reference_is_refused(action: str) -> None:
    with pytest.raises(CheckError) as error:
        checks.references(action, SECTION, nothing_known)
    assert refused(error) is Refusal.UNKNOWN_REFERENCE


# 7. No required field is empty.


def test_7_filled_fields_pass() -> None:
    checks.required(evidence=EIGHT, corrective_action="Repair it.")


@pytest.mark.parametrize("value", [None, "", " \n\t"])
def test_7_an_empty_field_is_refused(value: str | None) -> None:
    with pytest.raises(CheckError) as error:
        checks.required(evidence=EIGHT, corrective_action=value)
    assert refused(error) is Refusal.EMPTY_FIELD


# 8. The crew gave a structured answer.


@dataclass
class Result:
    pydantic: BaseModel | None


def test_8_a_structured_answer_is_taken() -> None:
    match = SectionMatch(code_section=None)
    assert checks.structured(Result(match), SectionMatch) is match


@pytest.mark.parametrize(
    "result",
    [None, Result(None), Result(ActionDraft(evidence=EIGHT, corrective_action="Fix."))],
    ids=["no result", "prose", "another model"],
)
def test_8_no_structured_answer_is_refused(result: Result | None) -> None:
    with pytest.raises(CheckError) as error:
        checks.structured(result, SectionMatch)
    assert refused(error) is Refusal.NO_STRUCTURED_OUTPUT


# The gate: the same checks on the report as it will be written.


def _finding(**changes: object) -> Finding:
    found = checks.quote(EIGHT, SECTION)
    good = Finding(
        violation=HPD_1,
        citation=checks.citation(SECTION, found),
        evidence=found.text,
        corrective_action="Repair the stairs.",
        confidence=1.0,
        match_method=MatchMethod.DECLARED,
    )
    citation = good.citation.model_copy(update=changes.pop("citation", {}))  # type: ignore[arg-type]
    return good.model_copy(update={"citation": citation, **changes})


def _report(*findings: Finding) -> ReportDraft:
    return ReportDraft(
        run_id=1,
        bbl="1008370012",
        model="ollama/qwen3.5:9b-q4_K_M@sha256:" + "a" * 64,
        rubric_version="rubric-v1",
        seed=1,
        violations_as_of={"hpd": None},
        corpus_version=1,
        inputs=(Violation(source="hpd", violation_id="1"),),
        findings=findings,
    )


def test_the_gate_passes_a_finding_built_through_the_checks() -> None:
    assert checks.gate(_report(_finding()), SECTIONS, nothing_known) == []


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"citation": {"code_section": "AC 28-302.1"}}, Refusal.SECTION_NOT_IN_CORPUS),
        ({"citation": {"code_section": "AC 28-303.1"}}, Refusal.SECTION_NOT_IN_FORCE),
        ({"citation": {"section_text": "Another text."}}, Refusal.CITATION_CHANGED),
        ({"citation": {"edition": "1968 Building Code"}}, Refusal.CITATION_CHANGED),
        ({"citation": {"page": 5}}, Refusal.WRONG_PAGE),
        (
            {"evidence": "All  buildings and all parts thereof and all"},
            Refusal.EVIDENCE_NOT_VERBATIM,
        ),
        ({"corrective_action": "Comply with AC 28-999.9."}, Refusal.UNKNOWN_REFERENCE),
    ],
    ids=[
        "section not stored",
        "repealed",
        "text changed",
        "edition changed",
        "page",
        "evidence not the text's own",
        "made-up reference",
    ],
)
def test_the_gate_refuses_what_the_checks_refuse(
    changes: dict[str, object], refusal: Refusal
) -> None:
    assert checks.gate(_report(_finding(**changes)), SECTIONS, nothing_known) == [(HPD_1, refusal)]


def test_every_refusal_is_a_code() -> None:
    assert all(re.fullmatch(CODE_PATTERN, refusal.value) for refusal in Refusal)
