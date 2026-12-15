"""``python -m evals.judge``: does the judge agree with the reviewer (``make eval-judge``)?

Deck, module 4: the judge is worth showing to a reviewer only if its advice tracks what a
person decides. This asks the judge (agents/crews/judge.py, the production call) about
every finding a person has reviewed, from one read-only snapshot, and compares:

- a finding the judge flags (one or more criteria) against one the reviewer rejected;
- for a finding both flag, whether the judge named one of the reviewer's criteria.

It writes nothing: the judge's answers here go to no report and no trace. It prints
counts and rates, then ``eval-json:`` lines (finding id, the two decisions, the
criteria); never a violation's, a section's or the model's text. The set is the reviews
in the database, so the numbers come with their n and say nothing beyond it.
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import Connection, create_engine, text

from agents import ollama, preflight
from agents.crews import judge
from agents.crews.guardrails import ModelCallError
from agents.model_pins import load_pins
from agents.models import Citation, Criterion, Finding, MatchMethod, Violation
from agents.settings import Settings

# A fixed seed: the same reviews give the same answers from the same model.
SEED: Final = 20_261_212

_REVIEWED: Final = text(
    """
    SELECT f.id, f.source, f.violation_id, f.code_section, f.section_title, f.section_text,
           f.edition, f.page, f.evidence, f.source_url, f.source_as_of, f.corrective_action,
           f.confidence, f.match_method, i.status, i.violation_class, i.violation_type,
           i.issued_on, i.description, i.law_texts, i.balance_due,
           r.decision, r.criteria
    FROM corrective_action_finding_reviews AS r
    JOIN corrective_action_findings AS f ON f.id = r.finding_id
    JOIN corrective_action_inputs AS i
        ON (i.report_id, i.source, i.violation_id) = (f.report_id, f.source, f.violation_id)
    ORDER BY f.id
    """
)


@dataclass(frozen=True, slots=True)
class Case:
    """One reviewed finding: what the reviewer decided, and the judge's answer (None: no
    answer it could stand by)."""

    finding_id: int
    rejected: bool
    criteria: tuple[str, ...]
    concerns: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class Summary:
    reviewed: int
    judged: int
    both_flag: int
    judge_only: int
    reviewer_only: int
    neither: int
    same_criterion: int

    @property
    def agreement(self) -> float | None:
        return _rate(self.both_flag + self.neither, self.judged)

    @property
    def precision(self) -> float | None:
        """Of the findings the judge flags, the share the reviewer rejected."""
        return _rate(self.both_flag, self.both_flag + self.judge_only)

    @property
    def recall(self) -> float | None:
        """Of the findings the reviewer rejected, the share the judge flagged."""
        return _rate(self.both_flag, self.both_flag + self.reviewer_only)

    def as_json(self) -> dict[str, Any]:
        return {
            "reviewed": self.reviewed,
            "judged": self.judged,
            "both_flag": self.both_flag,
            "judge_only": self.judge_only,
            "reviewer_only": self.reviewer_only,
            "neither": self.neither,
            "same_criterion": self.same_criterion,
            "agreement": self.agreement,
            "precision": self.precision,
            "recall": self.recall,
        }


def _rate(part: int, whole: int) -> float | None:
    return None if whole == 0 else round(part / whole, 3)


def score(cases: Iterable[Case]) -> Summary:
    """The judge against the reviewer, over the cases it answered."""
    every = list(cases)
    judged = [case for case in every if case.concerns is not None]
    flags = [(bool(case.concerns), case.rejected, case) for case in judged]
    return Summary(
        reviewed=len(every),
        judged=len(judged),
        both_flag=sum(1 for j, r, _ in flags if j and r),
        judge_only=sum(1 for j, r, _ in flags if j and not r),
        reviewer_only=sum(1 for j, r, _ in flags if r and not j),
        neither=sum(1 for j, r, _ in flags if not j and not r),
        same_criterion=sum(
            1 for j, r, case in flags if j and r and set(case.criteria) & set(case.concerns or ())
        ),
    )


def reviewed(connection: Connection) -> list[tuple[Violation, Finding, Case]]:
    """Every reviewed finding, as the judge reads it, with the reviewer's decision."""
    found = []
    for row in connection.execute(_REVIEWED).mappings():
        violation = Violation(
            source=row["source"],
            violation_id=row["violation_id"],
            status=row["status"],
            violation_class=row["violation_class"],
            violation_type=row["violation_type"],
            issued_on=row["issued_on"],
            description=row["description"],
            law_texts=tuple(row["law_texts"] or ()),
            balance_due=row["balance_due"],
        )
        finding = Finding(
            violation=violation.ref,
            citation=Citation(
                code_section=row["code_section"],
                section_title=row["section_title"],
                section_text=row["section_text"],
                edition=row["edition"],
                page=row["page"],
                source_url=row["source_url"],
                source_as_of=row["source_as_of"],
            ),
            evidence=row["evidence"],
            corrective_action=row["corrective_action"],
            confidence=row["confidence"],
            match_method=MatchMethod(row["match_method"]),
        )
        case = Case(
            finding_id=int(row["id"]),
            rejected=row["decision"] == "rejected",
            criteria=tuple(row["criteria"] or ()),
        )
        found.append((violation, finding, case))
    return found


Ask = Callable[[Violation, Finding], tuple[Criterion, ...] | None]


def production_ask(settings: Settings, model: str) -> Ask:
    """The production judge, with a fixed seed and no trace."""

    def ask(violation: Violation, finding: Finding) -> tuple[Criterion, ...] | None:
        return judge.judge(
            settings, violation, finding, seed=SEED, model=model, record=lambda _step: None
        )

    return ask


def evaluate(
    items: Sequence[tuple[Violation, Finding, Case]],
    ask: Ask,
    done: Callable[[Case], None] = lambda _case: None,
) -> list[Case]:
    answered = []
    for violation, finding, case in items:
        result = Case(case.finding_id, case.rejected, case.criteria, ask(violation, finding))
        answered.append(result)
        done(result)
    return answered


def lines(summary: Summary, model: str) -> list[str]:
    def shown(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.3f}"

    return [
        f"judge {model}: {summary.judged} of {summary.reviewed} reviewed findings answered",
        f"both flag {summary.both_flag}, judge only {summary.judge_only},"
        f" reviewer only {summary.reviewer_only}, neither {summary.neither}",
        f"agreement {shown(summary.agreement)}, precision {shown(summary.precision)},"
        f" recall {shown(summary.recall)}, same criterion {summary.same_criterion}"
        f" of {summary.both_flag}",
    ]


def print_json(case: Case) -> None:
    line = {
        "finding_id": case.finding_id,
        "reviewer": "rejected" if case.rejected else "accepted",
        "criteria": list(case.criteria),
        "judge": None if case.concerns is None else list(case.concerns),
    }
    print(f"eval-json: {json.dumps(line)}", flush=True)


def parse_args(argv: Sequence[str] | None, settings: Settings) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals.judge",
        description="The judge's advice against the reviewer's decisions, per finding.",
    )
    parser.add_argument(
        "--model",
        default=settings.agents_judge_model,
        help="the judge model, pinned in agents/models.json (default: the configured one)",
    )
    parser.add_argument("--limit", type=int, default=None, help="at most this many findings")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    base = Settings()
    args = parse_args(argv, base)
    if not args.model:
        print("eval-judge: no judge model: set AGENTS_JUDGE_MODEL or pass --model")
        return 1
    settings = base.model_copy(update={"agents_judge_model": args.model})
    pin = load_pins().get(args.model)
    engine = create_engine(settings.database_url)
    try:
        with (
            ollama.client(settings) as http,
            engine.connect().execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            ) as connection,
        ):
            problems = preflight.judge_problems(settings, http)
            if problems or pin is None:
                print(f"eval-judge: cannot start: {'; '.join(map(str, problems))}")
                return 1
            items = reviewed(connection)[: args.limit]
            connection.rollback()  # no transaction is held while the model answers
            print(f"eval-judge: {len(items)} reviewed findings, judge {args.model}")
            for loaded in ollama.loaded_models(http):
                if loaded.name != args.model:
                    ollama.unload(http, loaded.name)
            answered = evaluate(
                items, production_ask(settings, f"ollama/{args.model}@{pin.digest}"), print_json
            )
            ollama.unload(http, args.model)
    except (ollama.OllamaError, ModelCallError) as error:
        print(f"eval-judge: stopped: {error}")
        return 1
    finally:
        engine.dispose()
    summary = score(answered)
    for line in lines(summary, args.model):
        print(f"eval-judge: {line}")
    print(f"eval-json: {json.dumps({'summary': summary.as_json()})}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
