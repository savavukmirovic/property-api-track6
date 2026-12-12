"""The retrieval eval: expected keys the corpus cannot return are left out by one printed
rule, number variants run once more without the exact step, and the output names query
IDs, never query text."""

from collections.abc import Iterator, Sequence

import pytest
from sqlalchemy import Connection, Engine

from agents.settings import Settings
from evals import retrieval as eval_retrieval
from evals.golden import QueryKind, RetrievalQuery, ViolationRef, load_retrieval
from evals.retrieval import (
    NO_EXACT,
    KeyStatus,
    evaluate,
    json_lines,
    key_status,
    lines,
    scope,
    sections,
)
from tests.fake_ollama import FakeOllama
from tests.search_corpus import EMBED_TAG, load


@pytest.fixture
def corpus(loader_engine: Engine) -> Iterator[Connection]:
    load(loader_engine)
    with loader_engine.connect() as connection:
        yield connection


VIOLATION = ViolationRef(bbl="1008370012", source="hpd", id="1")


def query(query_id: str, text: str, *expected: str) -> RetrievalQuery:
    kind = {
        "vt": QueryKind.VIOLATION_TEXT,
        "nv": QueryKind.NUMBER_VARIANT,
        "pp": QueryKind.PARAPHRASE,
    }[query_id[:2]]
    violation = None if kind is QueryKind.NUMBER_VARIANT else VIOLATION
    return RetrievalQuery(
        id=query_id, kind=kind, query=text, expected=expected, violation=violation
    )


SECTIONS = {
    "AC 27-2005": True,
    "AC 27-2018": False,  # repealed
    "AC 27-2046": False,
    "AC 27-2046.1": True,  # the parent is repealed, a descendant is not
    "AC 28-301.1": True,
}


@pytest.mark.parametrize(
    ("key", "status"),
    [
        ("AC 27-2005", KeyStatus.OK),
        ("AC 27-2018", KeyStatus.NOT_IN_FORCE),
        ("AC 27-2046", KeyStatus.OK),
        ("AC 27-2099", KeyStatus.MISSING),
        ("AC 28-30", KeyStatus.MISSING),  # AC 28-301.1 is no descendant of AC 28-30
    ],
)
def test_a_key_counts_when_it_or_a_descendant_is_in_force(key: str, status: KeyStatus) -> None:
    assert key_status(key, SECTIONS) is status


def test_keys_the_corpus_cannot_return_are_left_out_and_a_query_with_none_is_dropped() -> None:
    queries = [
        query("vt-01", "paint peeling", "AC 27-2005", "AC 27-2018"),
        query("vt-02", "no heat", "AC 27-2018"),
        query("nv-01", "27-2099", "AC 27-2099"),
    ]

    scoped = scope(queries, SECTIONS)

    assert [(q.id, q.expected) for q in scoped.queries] == [("vt-01", ("AC 27-2005",))]
    assert [(e.key, e.status, e.queries) for e in scoped.exclusions] == [
        ("AC 27-2018", KeyStatus.NOT_IN_FORCE, ("vt-01", "vt-02")),
        ("AC 27-2099", KeyStatus.MISSING, ("nv-01",)),
    ]
    assert scoped.dropped == ["vt-02", "nv-01"]
    assert queries[0].expected == ("AC 27-2005", "AC 27-2018")  # the set is unchanged


def test_a_number_variant_runs_again_without_the_exact_step() -> None:
    calls: list[tuple[str, bool]] = []

    def search(text: str, exact: bool) -> Sequence[str]:
        calls.append((text, exact))
        return ["AC 28-301.1.2"] if exact else ["AC 27-2005", "AC 28-301.1"]

    report = evaluate(
        [
            query("nv-01", "28-301.1", "AC 28-301.1"),
            query("nv-02", "Title 28, section 301.1", "AC 28-301.1"),
            query("pp-01", "owner keeps it safe", "AC 28-301.1"),
        ],
        search,
    )

    assert calls == [
        ("28-301.1", True),
        ("28-301.1", False),
        ("Title 28, section 301.1", True),
        ("Title 28, section 301.1", False),
        ("owner keeps it safe", True),
    ]
    assert [(r.id, r.rank, r.rank_no_exact, r.parsed) for r in report.results] == [
        ("nv-01", 1, 2, True),
        ("nv-02", 1, 2, False),
        ("pp-01", 1, None, None),
    ]
    scores = report.scores()
    assert scores[NO_EXACT].recall == {1: 0.0, 5: 1.0, 10: 1.0}
    assert scores[NO_EXACT].mrr == 0.5
    assert scores["all"].queries == 3
    assert report.unparsed() == ["nv-02"]


def test_the_output_names_ids_and_never_query_text() -> None:
    secret = "REPAIR THE BROKEN PLASTER AT APT 5W"
    queries = [query("vt-01", secret, "AC 27-2005"), query("vt-02", "no heat", "AC 27-2018")]
    scoped = scope(queries, SECTIONS)
    report = evaluate(scoped.queries, lambda _text, _exact: ["AC 27-2005"])

    printed = lines(scoped, report) + json_lines(scoped, report)

    assert not any(secret in line or "no heat" in line for line in printed)
    assert "excluded: AC 27-2018 (not in force), expected by vt-02" in printed
    assert "not scored: vt-02 (no expected key left)" in printed
    assert '{"kind": "all", "mrr": 1.0, "queries": 1, ' in json_lines(scoped, report)[-1]


def test_the_golden_sets_number_variants_include_forms_the_parser_does_not_read() -> None:
    variants = [q for q in load_retrieval() if q.kind is QueryKind.NUMBER_VARIANT]

    report = evaluate(variants, lambda _text, _exact: [])

    # docs/track6/evaluation.md lists them; the set's sha256 is pinned (test_golden.py).
    assert report.unparsed() == ["nv-10", "nv-11", "nv-12", "nv-13", "nv-14", "nv-15", "nv-16"]


@pytest.mark.usefixtures("corpus")
def test_sections_reads_every_key_and_whether_it_is_in_force(loader_engine: Engine) -> None:
    with loader_engine.connect() as connection:
        found = sections(connection)

    assert found["AC 28-301.1"] is True
    assert found["AC 28-303.1"] is False  # repealed: no chunks


def test_the_command_scores_the_set_on_the_corpus(
    corpus: Connection,
    loader_db: Settings,
    fake: FakeOllama,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = loader_db.model_copy(
        update={"agents_ollama_url": fake.url, "agents_embed_model": EMBED_TAG}
    )
    monkeypatch.setattr(eval_retrieval, "Settings", lambda: settings)
    monkeypatch.setattr(
        eval_retrieval,
        "load_retrieval",
        lambda: [
            query("nv-01", "28-301.1", "AC 28-301.1"),
            query("pp-01", "exterior walls inspected", "AC 28-302.1"),
            query("vt-01", "an old rule", "AC 28-303.1"),
        ],
    )

    assert eval_retrieval.main([]) == 0

    out = capsys.readouterr().out.splitlines()
    assert "eval-retrieval: excluded: AC 28-303.1 (not in force), expected by vt-01" in out
    assert "eval-retrieval: not scored: vt-01 (no expected key left)" in out
    assert "exterior walls" not in "\n".join(out)
    assert any(
        line.startswith('eval-json: {"kind": "all", "mrr": 1.0, "queries": 2') for line in out
    )
    assert any(line.startswith(f'eval-json: {{"kind": "{NO_EXACT}"') for line in out)
