"""Reports for the tests: a lot whose violations were fetched, its violations, and a
finding built the way the flow builds one, through the checks."""

from collections.abc import Sequence

from sqlalchemy import Connection, text

from agents import checks
from agents.models import (
    Finding,
    MatchMethod,
    NotAnalysed,
    NotAnalysedReason,
    ReportDraft,
    Violation,
    ViolationRef,
)
from agents.report_store import Run

BBL = "1008370012"
OTHER_BBL = "1015590019"
MODEL = "ollama/qwen3.5:9b-q4_K_M@sha256:" + "a" * 64
# Eight words of AC 28-301.1 in tests/search_corpus.py.
EVIDENCE = "All buildings and all parts thereof and all other structures"


def fetched(connection: Connection, bbl: str = BBL) -> None:
    """The lot's HPD violations were fetched once."""
    connection.execute(
        text(
            """
            INSERT INTO bbl_fetches (bbl, fetch_key, status, last_attempt_at, last_success_at)
            VALUES (:bbl, 'hpd_violations', 'ok', now(), now())
            ON CONFLICT DO NOTHING
            """
        ),
        {"bbl": bbl},
    )


def violation(violation_id: str, source: str = "hpd") -> Violation:
    return Violation.model_validate(
        {
            "source": source,
            "violation_id": violation_id,
            "status": "open",
            "violation_class": "C",
            "description": "Repair the broken stairs.",
            "law_texts": ["AC 28-301.1"],
        }
    )


def finding(
    connection: Connection,
    ref: ViolationRef,
    key: str = "AC 28-301.1",
    evidence: str = EVIDENCE,
    action: str = "Repair the stairs and keep the building safe.",
) -> Finding:
    """A finding as the flow builds it: the stored section, the evidence quoted from it."""
    section = checks.cited_section(key, checks.read_sections(connection, [key]))
    quoted = checks.quote(evidence, section)
    return Finding(
        violation=ref,
        citation=checks.citation(section, quoted),
        evidence=quoted.text,
        corrective_action=action,
        confidence=1.0,
        match_method=MatchMethod.DECLARED,
    )


def draft(
    run: Run,
    inputs: Sequence[Violation],
    findings: Sequence[Finding] = (),
    not_analysed: Sequence[NotAnalysed] = (),
) -> ReportDraft:
    return ReportDraft(
        run_id=run.id,
        bbl=run.bbl,
        model=MODEL,
        rubric_version="rubric-v1+0123abcd",
        seed=run.seed,
        violations_as_of={"hpd": None},
        corpus_version=1,
        inputs=tuple(inputs),
        findings=tuple(findings),
        not_analysed=tuple(not_analysed),
    )


def left_out(
    ref: ViolationRef, reason: NotAnalysedReason, detail: str | None = None
) -> NotAnalysed:
    return NotAnalysed(violation=ref, reason=reason, detail=detail)
