"""What a model may answer and what a report holds (agents/models.py)."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from agents.models import (
    ActionDraft,
    Citation,
    Finding,
    MatchMethod,
    NotAnalysed,
    NotAnalysedReason,
    ReportDraft,
    SectionMatch,
    Violation,
    ViolationRef,
)

HPD_1 = ViolationRef(source="hpd", violation_id="1")
HPD_2 = ViolationRef(source="hpd", violation_id="2")
ECB_1 = ViolationRef(source="ecb", violation_id="1")
CITATION = Citation(
    code_section="AC 28-301.1",
    section_title="Owner's responsibilities",
    section_text="All buildings and all parts thereof shall be maintained in a safe condition.",
    edition="2022",
    page=4,
    source_url="https://www.nyc.gov/assets/buildings/codes/title28.pdf",
    source_as_of=date(2026, 4, 17),
)


def finding(ref: ViolationRef = HPD_1, **changes: Any) -> Finding:
    fields: dict[str, Any] = {
        "violation": ref,
        "citation": CITATION,
        "evidence": "All buildings and all parts thereof shall be maintained",
        "corrective_action": "Repair it.",
        "confidence": 1.0,
        "match_method": MatchMethod.DECLARED,
    }
    return Finding.model_validate(fields | changes)


def report(
    inputs: tuple[ViolationRef, ...],
    findings: tuple[Finding, ...] = (),
    left: tuple[ViolationRef, ...] = (),
    **changes: Any,
) -> ReportDraft:
    fields: dict[str, Any] = {
        "run_id": 1,
        "bbl": "1008370012",
        "model": "ollama/qwen3.5:9b-q4_K_M@sha256:" + "a" * 64,
        "rubric_version": "rubric-v1",
        "seed": 1,
        "violations_as_of": {"hpd": None, "ecb": "2026-12-01T00:00:00Z"},
        "corpus_version": 1,
        "inputs": tuple(Violation(source=r.source, violation_id=r.violation_id) for r in inputs),
        "findings": findings,
        "not_analysed": tuple(
            NotAnalysed(violation=r, reason=NotAnalysedReason.NO_MATCH) for r in left
        ),
    }
    return ReportDraft.model_validate(fields | changes)


def test_the_models_answer_only_their_fields() -> None:
    with pytest.raises(ValidationError):
        SectionMatch.model_validate({"code_section": "AC 28-301.1", "confidence": 0.9})
    with pytest.raises(ValidationError):
        ActionDraft.model_validate(
            {"evidence": "x", "corrective_action": "y", "code_section": "AC 28-301.1"}
        )
    assert SectionMatch.model_validate({"code_section": None}).code_section is None


def test_inputs_are_the_findings_and_the_violations_not_analysed() -> None:
    written = report((HPD_1, HPD_2, ECB_1), (finding(HPD_1),), (HPD_2, ECB_1))
    assert len(written.inputs) == 3


@pytest.mark.parametrize(
    ("inputs", "found", "left"),
    [
        ((), (), ()),
        ((HPD_1, HPD_2), (HPD_1,), ()),
        ((HPD_1,), (HPD_1,), (HPD_1,)),
        ((HPD_1,), (HPD_1, HPD_1), ()),
        ((HPD_1,), (HPD_1, ECB_1), ()),
        ((HPD_1, HPD_1), (HPD_1,), ()),
    ],
    ids=["no inputs", "one left over", "both", "found twice", "not an input", "input twice"],
)
def test_a_report_that_breaks_the_invariant_is_refused(
    inputs: tuple[ViolationRef, ...],
    found: tuple[ViolationRef, ...],
    left: tuple[ViolationRef, ...],
) -> None:
    with pytest.raises(ValidationError):
        report(inputs, tuple(finding(ref) for ref in found), left)


@pytest.mark.parametrize(
    "changes",
    [
        {"match_method": MatchMethod.DECLARED, "confidence": 0.8},
        {"confidence": 1.2},
        {"evidence": "   "},
        {"corrective_action": ""},
    ],
    ids=["declared but unsure", "over one", "blank evidence", "no action"],
)
def test_a_finding_is_checked(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        finding(**changes)


def test_an_agent_match_carries_its_confidence() -> None:
    assert finding(match_method=MatchMethod.AGENT, confidence=0.42).confidence == 0.42


@pytest.mark.parametrize("detail", ["The model said none", "Bad", "", "x-y"])
def test_a_violation_not_analysed_has_a_detail_code_only(detail: str) -> None:
    with pytest.raises(ValidationError):
        NotAnalysed(violation=HPD_1, reason=NotAnalysedReason.NO_MATCH, detail=detail)


@pytest.mark.parametrize(
    "changes",
    [
        {"model": "qwen3.5:9b"},
        {"model": "ollama/qwen3.5:9b"},
        {"bbl": "0008370012"},
        {"violations_as_of": {"bis": None}},
    ],
    ids=["bare tag", "no digest", "bbl", "unknown source"],
)
def test_a_report_names_its_model_lot_and_sources(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        report((HPD_1,), (), (HPD_1,), **changes)


@pytest.mark.parametrize(
    "change",
    [
        {"code_section": "BC 1008.1"},
        {"code_section": "AC 28-999.9"},
        {"code_section": "28-301.1"},
        {"source_url": "http://www.nyc.gov/title28.pdf"},
        {"page": 0},
    ],
)
def test_a_citation_is_of_the_corpus_and_served_over_https(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Citation.model_validate(CITATION.model_dump() | change)


def test_a_violation_is_named_by_its_source_and_id() -> None:
    assert str(ECB_1) == "ecb:1"
    assert ECB_1 != HPD_1
    assert Violation(source="ecb", violation_id="1").ref == ECB_1
