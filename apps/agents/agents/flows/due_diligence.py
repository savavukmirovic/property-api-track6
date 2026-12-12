"""One corrective-action report: the flow a run goes through (D5).

``DueDiligenceFlow`` is a CrewAI ``Flow`` with synchronous steps:

1. ``load``: the lot's violations from the API's cache (agents/violations.py);
2. ``route``: what each violation needs, before any model runs: a declared section, a
   search, or a reason to leave it out (closed, outside the corpus, repealed, no text,
   over the cap);
3. ``analyse``: per violation, in priority order, within its budget: the search and
   the matcher when it names no stored section, then the drafter. A small crew per
   violation and step, inside the guardrail loop; what it refuses stays in the trace;
4. ``assemble``: the findings, each checked against its violation and its section
   (checks 2 and 4), with the code's own citation, page and confidence;
5. ``write``: the Layer-1 gate and the report, with the run's end, in one transaction
   (agents/report_store.py).

The run's connection holds no transaction while a model answers: each read ends its
own at once. The report's transaction begins only when it is written, so the database
dates the report and the run's end then, not when the run first read the corpus. A
caller that hands over a connection already in a transaction keeps it: the fabrication
drill rolls each variant back (agents/drill.py), and the report goes in a savepoint.

A violation the flow cannot stand by is left out with its reason: ``no_match``,
``guardrail_failed``, ``budget``. A failure that is not the violation's (the API, a
model call) fails the run with a code (``RunFailedError``).

The confidence of a declared section is 1. A matched one gets its search score over the
best score the vector and text steps can give together (each ranking it first), at most
1: the share of the search's agreement it had.
"""

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

import httpx
from crewai.flow.flow import Flow, listen, start
from pydantic import BaseModel
from sqlalchemy import Connection, text

from agents import checks, report_store
from agents.checks import StoredSection
from agents.crews import drafter, matcher
from agents.crews.guardrails import Record
from agents.model_pins import load_pins
from agents.models import (
    Finding,
    MatchMethod,
    NotAnalysed,
    NotAnalysedReason,
    ReportDraft,
    ViolationRef,
)
from agents.prompts import RUBRIC_VERSION
from agents.report_store import Run, RunStep
from agents.retrieval import RRF_K, Hit, Retriever
from agents.settings import WorkerSettings
from agents.violations import Plan, Route, ViolationRecords, Work, fetch, plan

_Known = Callable[[Iterable[str]], set[str]]

# The best fused score without the exact step: first in both the vector and text steps.
BEST_SEARCH_SCORE: Final = 2.0 / (RRF_K + 1)

_STORED: Final = text(
    """
    SELECT s.section_key,
           EXISTS (SELECT 1 FROM code_chunks AS c WHERE c.section = s.section_key)
    FROM code_sections AS s WHERE s.section_key = ANY(:keys)
    """
)


class RunFailedError(RuntimeError):
    """The run cannot go on, for ``code``: the worker ends it as failed."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass
class Job:
    """What one run works with. ``record`` and ``progress`` commit on their own
    connection, so the trace and the progress show while the run goes on."""

    run: Run
    settings: WorkerSettings
    connection: Connection
    api: httpx.Client
    retriever: Retriever
    record: Record
    progress: Callable[[int, int], None]
    corpus_version: int
    clock: Callable[[], float] = time.monotonic


@dataclass
class _Work:
    records: ViolationRecords | None = None
    plan: Plan | None = None
    findings: list[Finding] = field(default_factory=list)
    left: list[NotAnalysed] = field(default_factory=list)


class ReportState(BaseModel):
    """What the flow says about itself: counts only, never violation text."""

    inputs: int = 0
    to_analyse: int = 0
    findings: int = 0
    report_id: int | None = None


def model_name(tag: str) -> str:
    """The chat model as a report names it: ``ollama/<tag>@sha256:<digest>``."""
    pin = load_pins().get(tag)
    if pin is None or pin.role != "llm":
        raise RunFailedError("model_not_pinned", tag)
    return f"ollama/{tag}@{pin.digest}"


def stored_sections(connection: Connection) -> Callable[[Sequence[str]], Mapping[str, bool]]:
    def stored(keys: Sequence[str]) -> Mapping[str, bool]:
        rows = connection.execute(_STORED, {"keys": list(keys)})
        return {str(key): bool(in_force) for key, in_force in rows}

    return stored


def confidence(hit: Hit) -> float:
    return round(min(1.0, hit.score / BEST_SEARCH_SCORE), 3)


class DueDiligenceFlow(Flow[ReportState]):
    """load -> route -> analyse -> assemble -> write, for one run."""

    def __init__(self, job: Job) -> None:
        super().__init__()
        self._job = job
        self._work = _Work()
        self._model = model_name(job.settings.agents_llm_model)
        self._deadline = job.clock() + job.settings.agents_report_budget
        # The flow ends only the transactions it opens itself, never its caller's.
        self._ends_reads = not job.connection.in_transaction()

    @start()
    def load(self) -> None:
        try:
            self._work.records = fetch(self._job.api, self._job.run.bbl)
        except Exception as error:
            code = getattr(error, "code", "api_unavailable")
            raise RunFailedError(str(code)) from error

    @listen(load)
    def route(self) -> None:
        records = self._records()
        found = self._read(
            lambda: plan(
                records,
                stored_sections(self._job.connection),
                max_violations=self._job.settings.agents_max_violations,
            )
        )
        if not any(v.status != "closed" for v in found.inputs):
            raise RunFailedError("nothing_to_analyse")
        self._work.plan = found
        self._work.left.extend(found.not_analysed)
        self.state.inputs = len(found.inputs)
        self.state.to_analyse = len(found.work)
        self._job.progress(0, len(found.work))
        self._step("route", f"{len(found.inputs)} inputs, {len(found.work)} to analyse")

    @listen(route)
    def analyse(self) -> None:
        found = self._plan()
        snapshot = [violation.ref for violation in found.inputs]
        known = self._read(lambda: checks.known_keys(self._job.connection))
        for done, work in enumerate(found.work):
            if self._job.clock() >= self._deadline:
                self._leave(work.ref, NotAnalysedReason.BUDGET)
            else:
                self._analyse(work, snapshot, known)
            self._job.progress(done + 1, len(found.work))

    @listen(analyse)
    def assemble(self) -> ReportDraft:
        records, found = self._records(), self._plan()
        self.state.findings = len(self._work.findings)
        return ReportDraft(
            run_id=self._job.run.id,
            bbl=self._job.run.bbl,
            model=self._model,
            rubric_version=RUBRIC_VERSION,
            seed=self._job.run.seed,
            violations_as_of=records.as_of(),
            corpus_version=self._job.corpus_version,
            supersedes_report_id=self._job.run.supersedes_report_id,
            inputs=found.inputs,
            findings=tuple(self._work.findings),
            not_analysed=tuple(self._work.left),
        )

    @listen(assemble)
    def write(self, report: ReportDraft) -> int:
        connection = self._job.connection
        self._end_read()
        with connection.begin_nested() if connection.in_transaction() else connection.begin():
            report_id = report_store.write_report(connection, report)
        self.state.report_id = report_id
        return report_id

    def _read[T](self, read: Callable[[], T]) -> T:
        """A read on the run's connection, its transaction ended at once."""
        try:
            return read()
        finally:
            self._end_read()

    def _end_read(self) -> None:
        if self._ends_reads and self._job.connection.in_transaction():
            self._job.connection.rollback()

    def _records(self) -> ViolationRecords:
        if self._work.records is None:
            raise RunFailedError("flow_incomplete", "no records loaded")
        return self._work.records

    def _plan(self) -> Plan:
        if self._work.plan is None:
            raise RunFailedError("flow_incomplete", "no plan")
        return self._work.plan

    # One violation

    def _analyse(self, work: Work, snapshot: Sequence[ViolationRef], known: _Known) -> None:
        deadline = min(
            self._deadline, self._job.clock() + self._job.settings.agents_violation_budget
        )
        snippet: str | None = None
        method = MatchMethod.DECLARED
        score = 1.0
        key = work.section
        if work.route is Route.SEARCH:
            hits = self._read(
                lambda: self._job.retriever.search(
                    matcher.violation_text(work.violation), limit=matcher.CANDIDATES
                )
            )
            chosen = matcher.match(
                self._job.settings,
                work.violation,
                hits,
                seed=self._job.run.seed,
                model=self._model,
                record=self._job.record,
                deadline=deadline,
            )
            if chosen.refused:
                self._leave(work.ref, self._why_none(deadline))
                return
            if chosen.key is None:
                self._leave(work.ref, NotAnalysedReason.NO_MATCH)
                return
            hit = next(h for h in hits if h.key == chosen.key)
            key, snippet, method, score = hit.key, hit.snippet, MatchMethod.AGENT, confidence(hit)
        if key is None:
            raise RunFailedError("flow_incomplete", "a declared violation without its section")
        try:
            stored = self._read(lambda: checks.read_sections(self._job.connection, [key]))
            section = checks.cited_section(key, stored)
        except checks.CheckError as error:
            self._refuse(work, "route", error.refusal)
            self._leave(work.ref, NotAnalysedReason.GUARDRAIL_FAILED, error.refusal.value)
            return
        written = drafter.draft(
            self._job.settings,
            work.violation,
            section,
            snippet=snippet,
            known=known,
            seed=self._job.run.seed,
            model=self._model,
            record=self._job.record,
            deadline=deadline,
        )
        if written is None:
            self._leave(work.ref, self._why_none(deadline))
            return
        try:
            self._findings_add(work, snapshot, key, section, written, method, score)
        except checks.CheckError as error:
            self._refuse(work, "assemble", error.refusal)
            self._leave(work.ref, NotAnalysedReason.GUARDRAIL_FAILED, error.refusal.value)

    def _findings_add(
        self,
        work: Work,
        snapshot: Sequence[ViolationRef],
        routed: str,
        section: StoredSection,
        written: drafter.Draft,
        method: MatchMethod,
        score: float,
    ) -> None:
        checks.drafted_section(section.key, routed)
        checks.own_violation(work.ref, work.ref, snapshot)
        self._work.findings.append(
            Finding(
                violation=work.ref,
                citation=checks.citation(section, written.evidence),
                evidence=written.evidence.text,
                corrective_action=written.corrective_action,
                confidence=score,
                match_method=method,
            )
        )

    def _why_none(self, deadline: float) -> NotAnalysedReason:
        if self._job.clock() >= deadline:
            return NotAnalysedReason.BUDGET
        return NotAnalysedReason.GUARDRAIL_FAILED

    def _leave(
        self, ref: ViolationRef, reason: NotAnalysedReason, detail: str | None = None
    ) -> None:
        self._work.left.append(NotAnalysed(violation=ref, reason=reason, detail=detail))

    def _refuse(self, work: Work, step: str, refusal: checks.Refusal) -> None:
        self._job.record(
            RunStep(step=step, verdict="rejected", violation=work.ref, reason=refusal.value)
        )

    def _step(self, step: str, reason: str) -> None:
        self._job.record(RunStep(step=step, verdict="info", reason=reason))


def run_report(job: Job) -> int:
    """Run the flow for ``job``. The report's id; ``RunFailedError`` when the run fails."""
    flow = DueDiligenceFlow(job)
    result = flow.kickoff()
    if not isinstance(result, int):
        raise RunFailedError("flow_incomplete")
    return result
