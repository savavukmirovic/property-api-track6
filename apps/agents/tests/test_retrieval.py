"""The hybrid search finds a section by its number in any form a violation writes it, and
by meaning; it finds only sections in force, and fuses the three steps as reciprocal rank
fusion does.

The corpus is written as the loader writes it (store.write_document), on the loaders' own
database (``loader_engine``). Embeddings are unit vectors on chosen axes; the fake query
embedder maps a query to one, so a test says which chunk is nearest.
"""

from collections.abc import Iterator, Sequence

import pytest
from sqlalchemy import Connection, Engine, text

from agents import retrieval
from agents.embed import query_text
from agents.retrieval import (
    EXACT_WEIGHT,
    RRF_K,
    CorpusMismatchError,
    Hit,
    Retriever,
    Step,
    check_embed_model,
    describe,
    fuse,
)
from agents.settings import Settings
from agents.tools.code_search import NO_HIT, PASSAGE_CHARS, CodeSearchInput, CodeSearchTool
from tests.fake_ollama import FakeOllama
from tests.search_corpus import EMBED_TAG, PINNED, TITLE_28, document, embed, load, write


@pytest.fixture
def corpus(loader_engine: Engine) -> Iterator[Connection]:
    """The search corpus loaded; a connection on it."""
    load(loader_engine)
    with loader_engine.connect() as connection:
        yield connection


def keys(hits: Sequence[Hit]) -> list[str]:
    return [hit.key for hit in hits]


@pytest.mark.parametrize(
    "query",
    [
        "28-301.1",
        "\N{SECTION SIGN}28-301.1",
        "AD. CODE SEC. 28-301.1",
        "the owner has to keep every building and structure safe",
    ],
)
def test_every_form_of_a_number_and_a_paraphrase_find_the_section(
    corpus: Connection, query: str
) -> None:
    hits = Retriever(corpus, embed).search(query)

    assert hits[0].key == "AC 28-301.1"
    assert hits[0].title == "Owner's responsibilities"
    assert (hits[0].page_start, hits[0].page_end, hits[0].page) == (1, 1, 1)
    assert "safe condition" in hits[0].snippet


def test_a_named_section_comes_with_its_descendants_in_numeric_order(corpus: Connection) -> None:
    hits = Retriever(corpus, embed).search("28-301.1")

    exact = sorted((hit.ranks[Step.EXACT], hit.key) for hit in hits if Step.EXACT in hit.ranks)
    assert exact == [(1, "AC 28-301.1"), (2, "AC 28-301.1.2"), (3, "AC 28-301.1.10")]
    assert keys(hits)[:3] == ["AC 28-301.1", "AC 28-301.1.2", "AC 28-301.1.10"]


def test_without_the_exact_step_the_words_still_find_a_number(corpus: Connection) -> None:
    hits = Retriever(corpus, embed).search("28-301.1", exact=False)

    assert hits[0].key == "AC 28-301.1"
    assert all(Step.EXACT not in hit.ranks for hit in hits)
    assert set(hits[0].ranks) == {Step.VECTOR, Step.TEXT}


def test_a_repealed_section_is_never_found(corpus: Connection) -> None:
    retriever = Retriever(corpus, embed)

    assert retriever.exact("28-303.1").keys == []
    assert "AC 28-303.1" not in keys(retriever.search("28-303.1 Repealed by local law"))


def test_a_section_only_a_superseded_edition_holds_stays_searchable(
    corpus: Connection, loader_engine: Engine
) -> None:
    # Until the edition is pruned (docs/track6/corpus.md): it may be the only one with it.
    with loader_engine.begin() as connection:
        connection.execute(
            text("UPDATE corpus_documents SET fingerprint = 'superseded' WHERE url LIKE '%hmc%'")
        )
    retriever = Retriever(corpus, embed)

    assert retriever.exact("27-2005").keys == ["AC 27-2005"]
    assert retriever.search("landlord must fix the apartment")[0].key == "AC 27-2005"


def test_a_key_outside_the_corpus_adds_nothing(corpus: Connection) -> None:
    retriever = Retriever(corpus, embed)

    assert retriever.exact("27-129 of the 1968 building code").keys == []
    assert retriever.search("27-129")  # the vector step still answers


def test_the_text_step_matches_any_word_not_all(corpus: Connection) -> None:
    found = Retriever(corpus, embed).words("exterior walls of a spaceship")

    assert found.keys[0] == "AC 28-302.1"


@pytest.mark.parametrize("query", ["the of and", "'; DROP TABLE code_chunks; --", "a\\b & | !"])
def test_the_text_step_takes_any_query(corpus: Connection, query: str) -> None:
    count = text("SELECT count(*) FROM code_chunks")
    before = corpus.execute(count).scalar_one()

    Retriever(corpus, embed).words(query)  # no error, whatever it finds

    assert corpus.execute(count).scalar_one() == before == 6


def test_a_blank_query_finds_nothing_and_a_limit_is_kept(corpus: Connection) -> None:
    retriever = Retriever(corpus, embed)

    assert retriever.search("   ") == []
    assert len(retriever.search("building", limit=2)) == 2
    with pytest.raises(ValueError, match="limit"):
        retriever.search("building", limit=0)


def test_fusion_is_reciprocal_rank_with_the_exact_step_weighed_double() -> None:
    found = {
        Step.EXACT: retrieval._Found(["AC 28-301.1"], {"AC 28-301.1": (1, "x")}),
        Step.VECTOR: retrieval._Found(
            ["AC 28-302.1", "AC 28-301.1"], {"AC 28-302.1": (1, "y"), "AC 28-301.1": (1, "x")}
        ),
        Step.TEXT: retrieval._Found(["AC 28-302.1"], {"AC 28-302.1": (1, "y")}),
    }

    fused = fuse(found)

    assert [key for key, _, _ in fused] == ["AC 28-301.1", "AC 28-302.1"]
    assert fused[0][1] == pytest.approx(EXACT_WEIGHT / (RRF_K + 1) + 1 / (RRF_K + 2))
    assert fused[1][1] == pytest.approx(2 / (RRF_K + 1))
    assert fused[0][2] == {Step.EXACT: 1, Step.VECTOR: 2}


def test_equal_scores_go_in_numeric_key_order() -> None:
    names = ["AC 28-301.1.10", "AC 28-301.1.2"]
    found = {
        Step.VECTOR: retrieval._Found(names[:1], {names[0]: (1, "")}),
        Step.TEXT: retrieval._Found(names[1:], {names[1]: (1, "")}),
    }

    assert [key for key, _, _ in fuse(found)] == ["AC 28-301.1.2", "AC 28-301.1.10"]


def test_the_corpus_must_be_embedded_by_the_pinned_model(
    loader_engine: Engine, corpus: Connection
) -> None:
    assert check_embed_model(corpus, EMBED_TAG) == PINNED
    with pytest.raises(CorpusMismatchError, match="not pinned"):
        check_embed_model(corpus, "nomic-embed-text:latest")
    with loader_engine.begin() as connection:
        write(
            connection,
            document("other", "AC 28-3"),
            {"AC 28-399.1": ("T", "Body.", 7)},
            embed_model=None,
        )
    with pytest.raises(CorpusMismatchError, match="embedded with"):
        check_embed_model(corpus, EMBED_TAG)


def test_an_empty_corpus_cannot_be_searched(loader_engine: Engine) -> None:
    with loader_engine.connect() as connection, pytest.raises(CorpusMismatchError, match="empty"):
        check_embed_model(connection, EMBED_TAG)


def test_a_hit_reads_as_one_short_entry() -> None:
    hit = Hit("AC 28-301.1", "Owner's", 3, 4, 0.03, {Step.EXACT: 1}, 4, "word " * 100)

    line = describe(hit, snippet_chars=40)

    assert line.startswith("AC 28-301.1 Owner's (pages 3-4; exact #1)\n  p. 4: word word")
    assert line.endswith("...")
    assert len(line.splitlines()[1]) <= len("  p. 4: ") + 40


def test_the_tool_returns_the_hits_as_text(corpus: Connection) -> None:
    retriever = Retriever(corpus, embed)
    tool = CodeSearchTool(search=retriever.search, limit=2)

    answer = tool.run(query="28-301.1")

    assert answer.startswith("1. AC 28-301.1 Owner's responsibilities")
    assert "2. AC 28-301.1.2" in answer
    assert "3." not in answer
    assert CodeSearchTool(search=lambda _: []).run(query="anything") == NO_HIT

    long = Hit("AC 27-2115", "Long", 1, 9, 0.1, {Step.VECTOR: 1}, 2, "word " * 1000)
    passage = CodeSearchTool(search=lambda _: [long]).run(query="x").splitlines()[1]
    assert len(passage) == len("  p. 2: ") + PASSAGE_CHARS


def test_the_tool_takes_one_query_and_nothing_else() -> None:
    assert CodeSearchTool(search=lambda _: []).args_schema is CodeSearchInput
    with pytest.raises(ValueError):
        CodeSearchInput.model_validate({"query": ""})
    with pytest.raises(ValueError):
        CodeSearchInput.model_validate({"query": "x", "limit": 50})


@pytest.fixture
def stack_settings(loader_db: Settings, fake: FakeOllama, monkeypatch: pytest.MonkeyPatch) -> None:
    """``Settings()`` in agents.retrieval: the loaders' database and the fake Ollama."""
    settings = loader_db.model_copy(
        update={"agents_ollama_url": fake.url, "agents_embed_model": EMBED_TAG}
    )
    monkeypatch.setattr(retrieval, "Settings", lambda: settings)


@pytest.mark.usefixtures("stack_settings")
def test_the_command_prints_the_hits_for_an_instructed_query(
    corpus: Connection, fake: FakeOllama, capsys: pytest.CaptureFixture[str]
) -> None:
    assert retrieval.main(["28-301.1", "--limit", "3"]) == 0

    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(" 1. AC 28-301.1 Owner's responsibilities (page 1; exact #1")
    assert sum(1 for line in out if line[:3].strip().rstrip(".").isdigit()) == 3
    (embedded,) = [r.body for r in fake.requests if r.path == "/api/embed"]
    assert embedded["input"] == [query_text("28-301.1")]


@pytest.mark.usefixtures("stack_settings")
def test_the_command_refuses_a_corpus_of_another_model(
    loader_engine: Engine, fake: FakeOllama, capsys: pytest.CaptureFixture[str]
) -> None:
    with loader_engine.begin() as connection:
        write(connection, document("ac28", "AC 28-3"), TITLE_28, embed_model=None)

    assert retrieval.main(["28-301.1"]) == 1

    assert "corpus-search: the corpus was embedded with other:tag" in capsys.readouterr().out
    assert fake.requests == []
