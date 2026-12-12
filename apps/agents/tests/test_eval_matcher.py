"""The matcher eval (bench part 2): the cases come from the golden set's violation texts,
every model gets the same candidates, the production matcher answers, and the output names
case IDs and counts, never violation text."""

import json
from collections.abc import Sequence

import pytest

from agents.retrieval import Hit
from agents.settings import ModelSettings, Settings
from evals.golden import QueryKind, RetrievalQuery, ViolationRef, load_retrieval
from evals.matcher import (
    SEED,
    Answer,
    Case,
    Outcome,
    cases,
    evaluate,
    json_lines,
    lines,
    outcome,
    production_choose,
)
from tests.fake_ollama import FakeOllama, chat_completion

TEXT = "OWNER FAILED TO MAINTAIN THE PUBLIC HALL SELF CLOSING DOOR IN GOOD REPAIR"


def query(query_id: str, kind: QueryKind, *expected: str) -> RetrievalQuery:
    violation = None
    if kind is not QueryKind.NUMBER_VARIANT:
        violation = ViolationRef(bbl="1008370012", source="hpd", id=query_id)
    return RetrievalQuery(
        id=query_id, kind=kind, query=f"{TEXT} {query_id}", expected=expected, violation=violation
    )


def case(case_id: str, *expected: str) -> Case:
    (found,) = cases([query(case_id, QueryKind.VIOLATION_TEXT, *expected)])
    return found


def test_the_cases_are_the_violation_texts_as_the_matcher_reads_them() -> None:
    built = cases(
        [
            query("vt-01", QueryKind.VIOLATION_TEXT, "AC 27-2005"),
            query("nv-01", QueryKind.NUMBER_VARIANT, "AC 27-2005"),
            query("pp-01", QueryKind.PARAPHRASE, "AC 27-2005"),
        ]
    )
    assert [c.id for c in built] == ["vt-01"]
    (only,) = built
    assert only.violation.source == "hpd"
    assert only.violation.violation_id == "vt-01"
    assert only.violation.description == f"{TEXT} vt-01"
    assert only.violation.law_texts == ()
    assert only.expected == ("AC 27-2005",)


def test_the_golden_set_has_violation_text_cases() -> None:
    assert len(cases(load_retrieval())) >= 15


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (Answer("AC 27-2005", refused=False, attempts=1, seconds=1.0), Outcome.RIGHT),
        (Answer("AC 28-301.1.1", refused=False, attempts=1, seconds=1.0), Outcome.RIGHT),
        (Answer("AC 27-2006", refused=False, attempts=1, seconds=1.0), Outcome.WRONG),
        (Answer("AC 28-301.10", refused=False, attempts=1, seconds=1.0), Outcome.WRONG),
        (Answer(None, refused=False, attempts=1, seconds=1.0), Outcome.NONE),
        (Answer(None, refused=True, attempts=3, seconds=1.0), Outcome.REFUSED),
        (Answer(None, refused=False, attempts=1, seconds=1.0, failed=True), Outcome.FAILED),
    ],
)
def test_an_answer_is_right_only_for_an_expected_key_or_a_descendant(
    answer: Answer, expected: Outcome
) -> None:
    assert outcome(answer, ("AC 27-2005", "AC 28-301.1")) is expected


def test_every_model_answers_every_case_on_the_same_candidates_and_is_unloaded() -> None:
    scored = [
        case("vt-01", "AC 27-2005"),
        case("vt-02", "AC 28-301.1"),
        case("vt-03", "AC 27-2010"),
    ]
    candidates: dict[str, Sequence[str]] = {
        "vt-01": ["AC 27-2005", "AC 27-2006"],
        "vt-02": ["AC 28-301.1.1", "AC 28-302.1"],
        "vt-03": ["AC 27-2006"],  # the expected key is not a candidate
    }
    picks = {
        ("small", "vt-01"): Answer("AC 27-2005", False, 1, 10.0),
        ("small", "vt-02"): Answer("AC 28-302.1", False, 2, 30.0),
        ("small", "vt-03"): Answer(None, False, 1, 5.0),
        ("large", "vt-01"): Answer("AC 27-2005", False, 1, 20.0),
        ("large", "vt-02"): Answer("AC 28-301.1.1", False, 1, 40.0),
        ("large", "vt-03"): Answer(None, True, 3, 90.0),
    }
    asked: list[tuple[str, str]] = []
    unloaded: list[str] = []

    def choose(model: str, item: Case) -> Answer:
        asked.append((model, item.id))
        return picks[(model, item.id)]

    scores = evaluate(["small", "large"], scored, candidates, choose, unload=unloaded.append)

    assert asked == [(m, c.id) for m in ("small", "large") for c in scored]
    assert unloaded == ["small", "large"]
    small, large = (score.summary() for score in scores)
    assert (small["right"], small["wrong"], small["none"], small["refused"]) == (1, 1, 1, 0)
    assert (large["right"], large["wrong"], large["none"], large["refused"]) == (2, 0, 0, 1)
    assert small["candidate_present"] == large["candidate_present"] == 2
    assert small["accuracy"] == round(1 / 3, 4)
    assert large["accuracy_when_present"] == 1.0
    assert small["attempts"] == 4
    assert large["seconds_median"] == 40.0


def test_the_output_names_cases_never_their_text() -> None:
    scored = [case("vt-01", "AC 27-2005")]
    scores = evaluate(
        ["small"],
        scored,
        {"vt-01": ["AC 27-2005"]},
        lambda _model, _case: Answer("AC 27-2005", False, 1, 3.0),
    )
    printed = lines(scores, ["vt-09"]) + json_lines(scores)
    assert all("OWNER" not in line for line in printed)
    assert printed[0] == "not scored: vt-09 (no expected key left)"
    records = [json.loads(line) for line in json_lines(scores)]
    assert records[0] == {
        "case": "vt-01",
        "model": "small",
        "outcome": "right",
        "candidate_present": True,
        "attempts": 1,
        "seconds": 3.0,
    }
    assert records[-1]["accuracy"] == 1.0


def test_a_failed_call_is_scored_and_each_model_is_reported_when_it_is_done() -> None:
    scored = [case("vt-01", "AC 27-2005"), case("vt-02", "AC 27-2010")]
    candidates: dict[str, Sequence[str]] = {"vt-01": ["AC 27-2005"], "vt-02": ["AC 27-2010"]}
    events: list[str] = []

    def choose(model: str, item: Case) -> Answer:
        events.append(f"ask {model} {item.id}")
        if (model, item.id) == ("large", "vt-01"):
            return Answer(None, False, 1, 110.0, failed=True)  # the runner died
        return Answer(item.expected[0], False, 1, 5.0)

    scores = evaluate(
        ["small", "large"],
        scored,
        candidates,
        choose,
        unload=lambda model: events.append(f"unload {model}"),
        done=lambda score: events.append(f"done {score.model}"),
    )

    assert events == [
        "ask small vt-01",
        "ask small vt-02",
        "done small",
        "unload small",
        "ask large vt-01",
        "ask large vt-02",
        "done large",
        "unload large",
    ]
    large = scores[1].summary()
    assert (large["right"], large["failed"], large["accuracy"]) == (1, 1, 0.5)
    assert scores[0].summary()["failed"] == 0
    assert "failed" in lines(scores, [])[0]


def hit(key: str) -> Hit:
    return Hit(
        key=key,
        title=f"Section {key}",
        page_start=1,
        page_end=1,
        score=1.0,
        ranks={},
        page=1,
        snippet="The owner shall keep the premises in good repair.",
    )


def answer(code_section: str | None) -> object:
    return chat_completion(json.dumps({"code_section": code_section}))


def test_the_production_matcher_answers_with_its_guardrails_and_a_fixed_seed(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    settings = Settings().model_copy(update={"agents_ollama_url": fake.url})
    model = model_settings.agents_llm_model
    hits = {"vt-01": [hit("AC 27-2005"), hit("AC 27-2006")], "vt-02": [hit("AC 27-2010")]}
    choose = production_choose(settings, hits)

    fake.reply("/v1/chat/completions", answer("AC 99-9999"))  # not a candidate: refused
    fake.reply("/v1/chat/completions", answer("AC 27-2005"))
    first = choose(model, case("vt-01", "AC 27-2005"))
    assert (first.key, first.refused, first.attempts) == ("AC 27-2005", False, 2)

    for _ in range(3):
        fake.reply("/v1/chat/completions", chat_completion("not json at all"))
    second = choose(model, case("vt-02", "AC 27-2010"))
    assert (second.key, second.refused, second.attempts) == (None, True, 3)

    calls = fake.calls("/v1/chat/completions")
    assert len(calls) == 5
    assert calls[0].body["seed"] == SEED
    assert all(call.body["model"] == model for call in calls)


def test_a_model_call_that_fails_is_a_failed_answer_not_a_crash(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    settings = Settings().model_copy(update={"agents_ollama_url": fake.url})
    model = model_settings.agents_llm_model
    choose = production_choose(settings, {"vt-01": [hit("AC 27-2005")]})
    fake.reply("/v1/chat/completions", {"error": "model runner crashed"}, status=500)

    found = choose(model, case("vt-01", "AC 27-2005"))

    assert (found.key, found.refused, found.failed) == (None, False, True)
    assert outcome(found, ("AC 27-2005",)) is Outcome.FAILED
