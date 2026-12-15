"""The judge's eval: its advice against the reviewer's decisions (evals/judge.py)."""

import json

import pytest

from evals import judge as eval_judge
from evals.judge import Case, score


def test_the_judge_is_scored_against_the_reviewer_on_the_cases_it_answered() -> None:
    summary = score(
        [
            Case(1, rejected=True, criteria=("R3",), concerns=("R3", "R4")),  # both, same
            Case(2, rejected=True, criteria=("R1",), concerns=("R4",)),  # both, other
            Case(3, rejected=False, criteria=(), concerns=("R2",)),  # judge only
            Case(4, rejected=True, criteria=("R4",), concerns=()),  # reviewer only
            Case(5, rejected=False, criteria=(), concerns=()),  # neither
            Case(6, rejected=False, criteria=(), concerns=None),  # not answered
        ]
    )

    assert summary.reviewed == 6
    assert summary.judged == 5
    assert (summary.both_flag, summary.judge_only, summary.reviewer_only, summary.neither) == (
        2,
        1,
        1,
        1,
    )
    assert summary.same_criterion == 1
    assert summary.agreement == 0.6
    assert summary.precision == 0.667
    assert summary.recall == 0.667


def test_with_nothing_to_divide_by_a_rate_is_not_given() -> None:
    summary = score([Case(1, rejected=False, criteria=(), concerns=())])

    assert summary.precision is None
    assert summary.recall is None
    assert summary.agreement == 1.0
    assert "precision n/a" in eval_judge.lines(summary, "qwen3:14b-q4_K_M")[2]


def test_a_cases_line_holds_ids_and_codes_only(capsys: pytest.CaptureFixture[str]) -> None:
    eval_judge.print_json(Case(7, rejected=True, criteria=("R2",), concerns=("R2",)))

    line = capsys.readouterr().out.removeprefix("eval-json: ")
    assert json.loads(line) == {
        "finding_id": 7,
        "reviewer": "rejected",
        "criteria": ["R2"],
        "judge": ["R2"],
    }


def test_each_case_is_asked_once_in_order() -> None:
    asked: list[int] = []

    def ask(_violation: object, finding: object) -> tuple[str, ...]:
        asked.append(len(asked))
        return ("R1",)

    items = [(None, None, Case(i, rejected=False, criteria=())) for i in (10, 11)]
    answered = eval_judge.evaluate(items, ask)  # type: ignore[arg-type]

    assert [case.finding_id for case in answered] == [10, 11]
    assert all(case.concerns == ("R1",) for case in answered)
    assert asked == [0, 1]
