"""The matcher's accuracy on the golden set: bench part 2, the choice of the chat model (D6).

Run in the stack, with the corpus loaded and the candidate models pulled
(``make eval-matcher ARGS="--models qwen3.5:9b-q4_K_M gemma4:12b-it-qat"``):

    python -m evals.matcher --models qwen3.5:9b-q4_K_M gemma4:12b-it-qat

The cases are the golden set's violation-text questions (evals/golden/retrieval.jsonl):
real violations that declare their section, with the citation removed, so the right
answer is known. Expected keys the corpus cannot return are left out by the retrieval
eval's rule (``evals.retrieval.scope``), and a case left with none is not scored.

Each case is searched once, as the flow searches (``Retriever.search`` on the matcher's
violation text, top ``matcher.CANDIDATES``), and every model gets the same candidates. The
matcher is the production one (``agents.crews.matcher.match``): the same prompt,
guardrails and retries, with a fixed seed. Its answer is

- right: an expected key or a descendant;
- wrong: another candidate;
- none: it said no candidate fits;
- refused: every attempt was refused (no structured answer, or not a candidate);
- failed: a call to the model failed (Ollama answered with an error, or its runner died).
  The case counts against the model and the eval goes on, so one crash does not lose
  the answers already given.

A case whose candidates hold no expected key cannot be right: accuracy is given over all
cases and over the cases whose candidates hold one. Seconds are per case, all attempts
included. Each model is unloaded before the next is loaded.

Each model's ``eval-json:`` lines print as soon as it is done: one per case (id, outcome,
attempts, seconds) and one for the model. The table of every model prints at the end. No
violation text is printed.
"""

import argparse
import json
import statistics
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Final

from sqlalchemy import create_engine

from agents import ollama
from agents.bench import model_problems
from agents.crews import matcher
from agents.crews.guardrails import ModelCallError
from agents.embed import Embedder
from agents.flows.due_diligence import model_name
from agents.models import Violation
from agents.report_store import RunStep
from agents.retrieval import (
    EMBED_TIMEOUT,
    CorpusMismatchError,
    Hit,
    Retriever,
    check_embed_model,
)
from agents.settings import Settings
from evals.golden import QueryKind, RetrievalQuery, load_retrieval
from evals.metrics import is_hit
from evals.retrieval import scope, sections

SEED: Final = 20_261_211  # one fixed seed: every model answers the same cases the same way


class Outcome(StrEnum):
    RIGHT = "right"
    WRONG = "wrong"
    NONE = "none"
    REFUSED = "refused"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    violation: Violation
    expected: tuple[str, ...]


def cases(queries: Iterable[RetrievalQuery]) -> list[Case]:
    """The violation-text questions as the matcher sees a violation: its text only."""
    found = []
    for query in queries:
        if query.kind is not QueryKind.VIOLATION_TEXT or query.violation is None:
            continue
        violation = Violation.model_validate(
            {
                "source": query.violation.source.value,
                "violation_id": query.violation.id,
                "description": query.query,
            }
        )
        found.append(Case(query.id, violation, query.expected))
    return found


@dataclass(frozen=True, slots=True)
class Answer:
    """The matcher's answer to one case: the key, whether it gave up, and its trace.
    ``failed`` says a call to the model failed, so there is no answer."""

    key: str | None
    refused: bool
    attempts: int
    seconds: float
    failed: bool = False


@dataclass(frozen=True, slots=True)
class CaseResult:
    id: str
    model: str
    outcome: Outcome
    candidate_present: bool
    attempts: int
    seconds: float


Choose = Callable[[str, Case], Answer]  # (model, case) -> the matcher's answer


def outcome(answer: Answer, expected: Sequence[str]) -> Outcome:
    if answer.failed:
        return Outcome.FAILED
    if answer.refused:
        return Outcome.REFUSED
    if answer.key is None:
        return Outcome.NONE
    return Outcome.RIGHT if is_hit(expected, answer.key) else Outcome.WRONG


@dataclass
class ModelScore:
    model: str
    load_before: str = ""
    load_after: str = ""
    results: list[CaseResult] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        counts = {o: sum(r.outcome is o for r in self.results) for o in Outcome}
        present = [r for r in self.results if r.candidate_present]
        right_present = sum(r.outcome is Outcome.RIGHT for r in present)
        seconds = [r.seconds for r in self.results]
        return {
            "model": self.model,
            "cases": len(self.results),
            "candidate_present": len(present),
            **{o.value: counts[o] for o in Outcome},
            "accuracy": _ratio(counts[Outcome.RIGHT], len(self.results)),
            "accuracy_when_present": _ratio(right_present, len(present)),
            "attempts": sum(r.attempts for r in self.results),
            "seconds_median": round(statistics.median(seconds), 1) if seconds else None,
            "seconds_max": round(max(seconds), 1) if seconds else None,
            "load_before": self.load_before,
            "load_after": self.load_after,
        }


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def load_average() -> str:
    try:
        return Path("/proc/loadavg").read_text().split()[0]
    except OSError:
        return "n/a"


def evaluate(
    models: Sequence[str],
    scored: Sequence[Case],
    candidates: Mapping[str, Sequence[str]],
    choose: Choose,
    *,
    unload: Callable[[str], None] = lambda _model: None,
    done: Callable[[ModelScore], None] = lambda _score: None,
) -> list[ModelScore]:
    """Every model on every case. ``candidates`` holds each case's keys, best first, from
    one search that every model shares. ``done`` gets each model's score as soon as the
    model has answered every case."""
    scores = []
    for model in models:
        score = ModelScore(model, load_before=load_average())
        for case in scored:
            keys = candidates[case.id]
            answer = choose(model, case)
            score.results.append(
                CaseResult(
                    id=case.id,
                    model=model,
                    outcome=outcome(answer, case.expected),
                    candidate_present=any(is_hit(case.expected, key) for key in keys),
                    attempts=answer.attempts,
                    seconds=answer.seconds,
                )
            )
        score.load_after = load_average()
        scores.append(score)
        done(score)
        unload(model)
    return scores


def lines(scores: Sequence[ModelScore], dropped: Sequence[str]) -> list[str]:
    """What the eval prints, without its prefix."""
    out = [f"not scored: {case_id} (no expected key left)" for case_id in dropped]
    out.append(
        f"{'model':<22} {'cases':>5} {'cand.':>5} {'right':>5} {'wrong':>5} {'none':>5} "
        f"{'refus.':>6} {'failed':>6} {'acc.':>6} {'acc|cand':>8} {'s med':>6} "
        f"{'s max':>6}  load"
    )
    for score in scores:
        row = score.summary()
        out.append(
            f"{score.model:<22} {row['cases']:>5} {row['candidate_present']:>5} "
            f"{row['right']:>5} {row['wrong']:>5} {row['none']:>5} {row['refused']:>6} "
            f"{row['failed']:>6} "
            f"{_show(row['accuracy']):>6} {_show(row['accuracy_when_present']):>8} "
            f"{_show(row['seconds_median']):>6} {_show(row['seconds_max']):>6}  "
            f"{score.load_before} -> {score.load_after}"
        )
    return out


def _show(value: object) -> str:
    return "-" if value is None else str(value)


def json_lines(scores: Sequence[ModelScore]) -> list[str]:
    records: list[dict[str, object]] = [
        {
            "case": result.id,
            "model": result.model,
            "outcome": result.outcome.value,
            "candidate_present": result.candidate_present,
            "attempts": result.attempts,
            "seconds": round(result.seconds, 1),
        }
        for score in scores
        for result in score.results
    ]
    records += [score.summary() for score in scores]
    return [json.dumps(record, sort_keys=True) for record in records]


def production_choose(settings: Settings, hits: Mapping[str, Sequence[Hit]]) -> Choose:
    """The production matcher, for each model in turn, on the case's search hits."""

    def choose(model: str, case: Case) -> Answer:
        steps: list[RunStep] = []
        started = time.monotonic()

        def attempts() -> int:
            return sum(1 for step in steps if step.verdict != "info")

        try:
            found = matcher.match(
                settings.model_copy(update={"agents_llm_model": model}),
                case.violation,
                hits[case.id],
                seed=SEED,
                model=model_name(model),
                record=steps.append,
            )
        except ModelCallError:
            return Answer(None, False, attempts(), time.monotonic() - started, failed=True)
        return Answer(found.key, found.refused, attempts(), time.monotonic() - started)

    return choose


def parse_args(argv: Sequence[str] | None, settings: Settings) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals.matcher",
        description="The matcher's accuracy on the golden set's violation texts, per model.",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        default=[settings.agents_llm_model],
        help="chat models, each pinned in agents/models.json (default: the configured one)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    settings = Settings()
    args = parse_args(argv, settings)
    queries = load_retrieval()
    engine = create_engine(settings.database_url)
    try:
        with (
            ollama.client(settings, timeout=settings.agents_llm_timeout) as http,
            ollama.client(settings, timeout=EMBED_TIMEOUT) as embed_http,
            engine.connect().execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            ) as connection,
        ):
            problems = model_problems(http, list(args.models))
            if problems:
                print(f"eval-matcher: cannot start: {'; '.join(problems)}")
                return 1
            check_embed_model(connection, settings.agents_embed_model)
            scoped = scope(queries, sections(connection))
            retriever = Retriever(connection, Embedder(settings, embed_http).embed_query)
            scored = cases(scoped.queries)
            hits = {
                case.id: retriever.search(
                    matcher.violation_text(case.violation), limit=matcher.CANDIDATES
                )
                for case in scored
            }
            print(f"eval-matcher: {len(scored)} cases, models {', '.join(args.models)}")
            scores = evaluate(
                args.models,
                scored,
                {case_id: [hit.key for hit in found] for case_id, found in hits.items()},
                production_choose(settings, hits),
                unload=lambda model: ollama.unload(http, model),
                done=print_json,
            )
    except CorpusMismatchError as error:
        print(f"eval-matcher: {error}")
        return 1
    except ollama.OllamaError as error:
        print(f"eval-matcher: stopped: {error}")
        return 1
    finally:
        engine.dispose()
    dropped = [
        q.id for q in queries if q.kind is QueryKind.VIOLATION_TEXT and q.id in scoped.dropped
    ]
    for line in lines(scores, dropped):
        print(f"eval-matcher: {line}")
    return 0


def print_json(score: ModelScore) -> None:
    for line in json_lines([score]):
        print(f"eval-json: {line}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
