"""Hierarchical delegation against the production Flow, on the matcher eval's cases.

Run in the stack, with the corpus loaded and the chat model pulled
(``make eval-hierarchical``):

    python -m evals.hierarchical [--limit 20]

The question is whether a CrewAI manager that delegates to the matcher and the drafter
does the work better, or cheaper, than the Flow, where code routes the violation from the
matcher to the drafter. Both answer the same cases, the golden set's violation texts as
``evals.matcher`` takes them (``matcher.cases``, ``retrieval.scope``), each searched once
and given the same candidates. Both run on the configured chat model with one fixed seed.

- **Flow**: the production matcher (``crews.matcher.match``), then, for the key it chose,
  the production drafter (``crews.drafter.draft``) on that section, each with its
  guardrail and retries, as the worker runs them.
- **Hierarchical**: ``llm.experimental_hierarchical_crew``, one task, "match, then draft",
  with the candidates in its text and a structured answer (``HierarchicalAnswer``); the
  manager delegates to the matcher and the drafter agents, built as production builds
  them. Its answer is held to the same Layer-1 checks the Flow's is: structured, a
  candidate, the section in the corpus, nothing empty, the evidence verbatim, every
  section the action names known. No retry: a refusal is the outcome.

Per approach it prints the section accuracy, the findings that pass the checks, the model
calls per case (CrewAI's LLM call events: every call, the manager's and the coworkers'),
seconds per case, and each refusal or error by its code or class (a delegation that
names no coworker, a manager that runs out of turns, no structured answer). Then
``eval-json:`` lines, one per case and approach, with ids and codes only. No violation or
section text is printed.

The hierarchical crew lives in evals only; production stays on the Flow
(docs/track6/evaluation.md says why, with these numbers).
"""

import argparse
import json
import statistics
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Final

from crewai import CrewOutput, Task
from crewai.events import LLMCallCompletedEvent, LLMCallFailedEvent, crewai_event_bus
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, create_engine

from agents import checks, ollama
from agents.bench import model_problems
from agents.checks import CheckError, StoredSection
from agents.crews import drafter, matcher
from agents.crews.guardrails import ModelCallError
from agents.embed import Embedder
from agents.flows.due_diligence import model_name
from agents.llm import chat_model, experimental_hierarchical_crew, kickoff, local_agent
from agents.models import Violation
from agents.prompts import (
    DRAFTER_BACKSTORY,
    DRAFTER_GOAL,
    DRAFTER_ROLE,
    MATCHER_BACKSTORY,
    MATCHER_GOAL,
    MATCHER_ROLE,
)
from agents.report_store import RunStep
from agents.retrieval import EMBED_TIMEOUT, CorpusMismatchError, Hit, Retriever, check_embed_model
from agents.settings import Settings
from evals.golden import load_retrieval
from evals.matcher import Case, cases
from evals.metrics import is_hit
from evals.retrieval import scope, sections

SEED: Final = 20_261_211  # evals.matcher's: the same cases, answered the same way
LIMIT: Final = 20  # cases, by default: a CPU spends minutes on each
FLOW: Final = "flow"
HIERARCHICAL: Final = "hierarchical"

# The one task of the hierarchical crew. Eval only: production prompts live in
# agents/prompts.py, and this one is not part of any version a report records.
TASK: Final = """A violation was issued for a building in New York City.

Violation ({source}, {violation_id}):
{violation_text}

Candidate sections of the New York City Administrative Code, best match first:
{candidates}

Work with your coworkers, in this order:
1. Ask the NYC code section matcher which one of these candidates the violation breaks,
   or whether none does. Give it the violation and the candidates above.
2. If it chose a section, ask the corrective action drafter, giving it the violation and
   that section's key and text, for evidence (at least eight consecutive words copied
   exactly from the section) and the corrective action (what the owner must do, within
   what the section requires).

Answer with the chosen key exactly as listed (or null when none fits), the evidence and
the corrective action (null when no section was chosen)."""
EXPECTED: Final = "The chosen candidate key or null, the evidence, and the corrective action."


class HierarchicalAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code_section: str | None = Field(
        description="The key of the one candidate the violation breaks, or null."
    )
    evidence: str | None = Field(
        description="At least eight consecutive words copied exactly from that section."
    )
    corrective_action: str | None = Field(
        description="What the owner must do to comply, within what the section requires."
    )


@dataclass(frozen=True, slots=True)
class Outcome:
    """One approach's result on one case."""

    key: str | None  # the section it settled on, None for none
    passed: bool  # a finding that passed every check, or a checked "none"
    code: str  # "finding", "none", a check's refusal, or an error's class
    calls: int
    seconds: float


@dataclass
class Score:
    approach: str
    results: dict[str, Outcome] = field(default_factory=dict)
    right: dict[str, bool] = field(default_factory=dict)

    def accuracy(self) -> float:
        return sum(self.right.values()) / len(self.right) if self.right else 0.0

    def findings(self) -> tuple[int, int]:
        """Findings that passed the checks, of the cases where a section was chosen."""
        chosen = [o for o in self.results.values() if o.key is not None]
        return sum(o.passed for o in chosen), len(chosen)

    def codes(self) -> Counter[str]:
        return Counter(o.code for o in self.results.values())

    def calls(self) -> float:
        return statistics.mean(o.calls for o in self.results.values()) if self.results else 0.0

    def seconds(self) -> float:
        values = [o.seconds for o in self.results.values()]
        return statistics.median(values) if values else 0.0


class CallCounter:
    """CrewAI's LLM calls, completed or failed, while it is entered."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.count = 0

    def _add(self, _source: Any, _event: Any) -> None:
        with self._lock:
            self.count += 1

    @contextmanager
    def counting(self) -> Iterator["CallCounter"]:
        with crewai_event_bus.scoped_handlers():
            crewai_event_bus.on(LLMCallCompletedEvent)(self._add)
            crewai_event_bus.on(LLMCallFailedEvent)(self._add)
            try:
                yield self
            finally:
                crewai_event_bus.flush()


Approach = Callable[[Case, Sequence[Hit]], tuple[str | None, bool, str]]


def measure(approach: Approach, case: Case, hits: Sequence[Hit]) -> Outcome:
    counter = CallCounter()
    started = time.monotonic()
    with counter.counting():
        key, passed, code = approach(case, hits)
    return Outcome(key, passed, code, counter.count, time.monotonic() - started)


def flow(
    settings: Settings,
    sections_of: Callable[[Sequence[str]], Mapping[str, StoredSection]],
    known: Callable[..., set[str]],
) -> Approach:
    """The worker's path: the matcher, then the drafter on its choice."""
    model = model_name(settings.agents_llm_model)

    def run(case: Case, hits: Sequence[Hit]) -> tuple[str | None, bool, str]:
        steps: list[RunStep] = []
        try:
            found = matcher.match(
                settings, case.violation, hits, seed=SEED, model=model, record=steps.append
            )
        except ModelCallError:
            return None, False, "ModelCallError"
        if found.refused:
            return None, False, refusal(steps)
        if found.key is None:
            return None, True, "none"
        section = sections_of([found.key]).get(found.key)
        if section is None or not section.in_force:
            return found.key, False, checks.Refusal.SECTION_NOT_IN_CORPUS.value
        snippet = next((hit.snippet for hit in hits if hit.key == found.key), None)
        try:
            drafted = drafter.draft(
                settings,
                case.violation,
                section,
                snippet=snippet,
                known=known,
                seed=SEED,
                model=model,
                record=steps.append,
            )
        except ModelCallError:
            return found.key, False, "ModelCallError"
        if drafted is None:
            return found.key, False, refusal(steps)
        return found.key, True, "finding"

    return run


def refusal(steps: Sequence[RunStep]) -> str:
    """The last refusal the guardrail recorded, as its code."""
    refused = [step.reason for step in steps if step.verdict == "rejected" and step.reason]
    return refused[-1] if refused else "rejected"


def task_text(violation: Violation, hits: Sequence[Hit]) -> str:
    return TASK.format(
        source=violation.source,
        violation_id=violation.violation_id,
        violation_text=matcher.violation_text(violation),
        candidates=matcher.candidates_text(hits),
    )


def hierarchical(
    settings: Settings,
    sections_of: Callable[[Sequence[str]], Mapping[str, StoredSection]],
    known: Callable[..., set[str]],
) -> Approach:
    """One hierarchical crew per case, its answer held to the Layer-1 checks."""

    def run(case: Case, hits: Sequence[Hit]) -> tuple[str | None, bool, str]:
        coworkers = [
            local_agent(
                role=MATCHER_ROLE,
                goal=MATCHER_GOAL,
                backstory=MATCHER_BACKSTORY,
                llm=chat_model(settings, seed=SEED),
            ),
            local_agent(
                role=DRAFTER_ROLE,
                goal=DRAFTER_GOAL,
                backstory=DRAFTER_BACKSTORY,
                llm=chat_model(settings, seed=SEED),
            ),
        ]
        task = Task(
            description=task_text(case.violation, hits),
            expected_output=EXPECTED,
            output_pydantic=HierarchicalAnswer,
        )
        try:
            crew = experimental_hierarchical_crew(
                manager=chat_model(settings, seed=SEED),
                agents=coworkers,
                tasks=[task],
                settings=settings,
            )
            output = kickoff(crew)
        except Exception as error:  # every failure is an outcome, by class
            return None, False, type(error).__name__
        return check(output, [hit.key for hit in hits], sections_of, known)

    return run


def check(
    output: CrewOutput,
    keys: Sequence[str],
    sections_of: Callable[[Sequence[str]], Mapping[str, StoredSection]],
    known: Callable[..., set[str]],
) -> tuple[str | None, bool, str]:
    """The hierarchical answer through the checks the Flow's answers pass."""
    try:
        answer = checks.structured(output, HierarchicalAnswer)
        key = checks.candidate(answer.code_section, keys)
    except CheckError as error:
        return None, False, error.refusal.value
    if key is None:
        return None, True, "none"
    try:
        section = checks.cited_section(key, sections_of([key]))
        evidence, action = answer.evidence or "", answer.corrective_action or ""
        checks.required(evidence=evidence, corrective_action=action)
        checks.quote(evidence, section)
        checks.references(action, section, known)
    except CheckError as error:
        return key, False, error.refusal.value
    return key, True, "finding"


def evaluate(
    scored: Sequence[Case],
    hits: Mapping[str, Sequence[Hit]],
    approaches: Mapping[str, Approach],
    *,
    done: Callable[[str, Case, Outcome], None] = lambda *_: None,
) -> list[Score]:
    """Each approach on every case, one approach after the other."""
    scores = []
    for name, approach in approaches.items():
        score = Score(name)
        for case in scored:
            outcome = measure(approach, case, hits[case.id])
            score.results[case.id] = outcome
            score.right[case.id] = outcome.key is not None and is_hit(case.expected, outcome.key)
            done(name, case, outcome)
        scores.append(score)
    return scores


def lines(scores: Sequence[Score]) -> list[str]:
    out = []
    for score in scores:
        passed, chosen = score.findings()
        codes = ", ".join(f"{code} {n}" for code, n in sorted(score.codes().items()))
        out.append(
            f"{score.approach}: section right {sum(score.right.values())}/{len(score.right)} "
            f"({score.accuracy():.2f}); findings passing the checks {passed}/{chosen}; "
            f"{score.calls():.1f} model calls per case; median {score.seconds():.0f} s per "
            f"case; outcomes: {codes}"
        )
    return out


def json_line(approach: str, case: Case, outcome: Outcome, right: bool) -> str:
    record = {
        "approach": approach,
        "case": case.id,
        "right": right,
        "passed": outcome.passed,
        "code": outcome.code,
        "calls": outcome.calls,
        "seconds": round(outcome.seconds, 1),
    }
    return f"eval-json: {json.dumps(record, sort_keys=True)}"


def summary_json(score: Score) -> str:
    passed, chosen = score.findings()
    record = {
        "approach": score.approach,
        "cases": len(score.results),
        "section_right": sum(score.right.values()),
        "findings_passed": passed,
        "findings_chosen": chosen,
        "calls_per_case": round(score.calls(), 2),
        "median_seconds": round(score.seconds(), 1),
        "outcomes": dict(sorted(score.codes().items())),
    }
    return f"eval-json: {json.dumps(record, sort_keys=True)}"


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals.hierarchical",
        description="Hierarchical delegation against the production Flow, per case.",
    )
    parser.add_argument("--limit", type=int, default=LIMIT, help=f"cases (default {LIMIT})")
    parser.add_argument(
        "--only", choices=(FLOW, HIERARCHICAL), default=None, help="run one approach only"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    engine = create_engine(settings.database_url)
    try:
        with (
            ollama.client(settings, timeout=settings.agents_llm_timeout) as http,
            ollama.client(settings, timeout=EMBED_TIMEOUT) as embed_http,
            engine.connect().execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            ) as connection,
        ):
            if problems := model_problems(http, [settings.agents_llm_model]):
                print(f"eval-hierarchical: cannot start: {'; '.join(problems)}")
                return 1
            check_embed_model(connection, settings.agents_embed_model)
            scored, hits = prepare(connection, settings, embed_http, args.limit)
            print(
                f"eval-hierarchical: {len(scored)} cases, model {settings.agents_llm_model}",
                flush=True,
            )
            sections_of = lambda keys: checks.read_sections(connection, keys)  # noqa: E731
            known = checks.known_keys(connection)
            approaches = {
                FLOW: flow(settings, sections_of, known),
                HIERARCHICAL: hierarchical(settings, sections_of, known),
            }
            if args.only:
                approaches = {args.only: approaches[args.only]}

            def done(name: str, case: Case, outcome: Outcome) -> None:
                right = outcome.key is not None and is_hit(case.expected, outcome.key)
                print(json_line(name, case, outcome, right), flush=True)

            scores = evaluate(scored, hits, approaches, done=done)
    except CorpusMismatchError as error:
        print(f"eval-hierarchical: {error}")
        return 1
    except ollama.OllamaError as error:
        print(f"eval-hierarchical: stopped: {error}")
        return 1
    finally:
        engine.dispose()
    for line in lines(scores):
        print(f"eval-hierarchical: {line}")
    for score in scores:
        print(summary_json(score))
    return 0


def prepare(
    connection: Connection, settings: Settings, embed_http: Any, limit: int
) -> tuple[list[Case], dict[str, list[Hit]]]:
    """The matcher eval's cases, the first ``limit``, each searched once."""
    scoped = scope(load_retrieval(), sections(connection))
    scored = cases(scoped.queries)[:limit]
    retriever = Retriever(connection, Embedder(settings, embed_http).embed_query)
    hits = {
        case.id: retriever.search(matcher.violation_text(case.violation), limit=matcher.CANDIDATES)
        for case in scored
    }
    return scored, hits


if __name__ == "__main__":
    sys.exit(main())
