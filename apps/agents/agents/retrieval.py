"""Hybrid search over the code corpus: by section number, by meaning and by words.

``Retriever.search`` runs three steps and fuses them by section:

- exact: the corpus keys ``find_sections`` reads in the query ("28-301.1",
  "§28-301.1", "AD. CODE SEC. 28-301.1" are all AC 28-301.1), each with its
  descendants (AC 28-301.1.2), in the order the query names them;
- vector: the ``VECTOR_LIMIT`` chunks nearest the query's embedding (cosine, the HNSW
  index), the query carrying the embedder's instruction prefix;
- text: the ``TEXT_LIMIT`` chunks with the best ``ts_rank_cd`` for any of the query's
  words (an OR of its lexemes, in the 'english' configuration of the generated column).

Each step ranks sections by their best chunk. Reciprocal rank fusion then gives a
section ``weight / (RRF_K + rank)`` per step that found it, the exact step weighing
``EXACT_WEIGHT``: a section the query names counts as much as one that both other steps
rank first, and more once either of them finds it too. Equal scores go in key order. A
hit carries its best chunk (page and text) from the step that ranked it highest.

Only sections in force are found: those with chunks (a repealed section has none). A
section only a superseded edition still holds stays searchable until that edition is
pruned, as docs/track6/corpus.md describes (pipelines/corpus/store.py).

A query must be embedded by the model that embedded the chunks: ``check_embed_model``
holds the corpus to the pinned embedding model before a search (agents/models.json).

``python -m agents.retrieval "query"`` prints the hits, for ``make corpus-search``.
"""

import argparse
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from sqlalchemy import Connection, create_engine, text

from agents import ollama
from agents.embed import Embedder
from agents.model_pins import pinned_embedding
from agents.sections import find_sections
from agents.settings import Settings

RRF_K: Final = 60
EXACT_WEIGHT: Final = 2.0
VECTOR_LIMIT: Final = 40
TEXT_LIMIT: Final = 40
DEFAULT_LIMIT: Final = 10
EMBED_TIMEOUT: Final = 120.0

# Each query reads chunks, so it finds only sections in force: a repealed section has
# none, and one in force has chunks numbered from 0 (store.py checks both).
_EXACT: Final = text(
    """
    SELECT c.section, c.page, c.content
    FROM code_chunks AS c
    WHERE c.chunk_index = 0
        AND (c.section = ANY(:keys)
             OR EXISTS (SELECT 1 FROM unnest(CAST(:keys AS text[])) AS k(key)
                        WHERE starts_with(c.section, k.key || '.')))
    """
)
# The index answers the inner query; the outer one orders equal distances by key.
_VECTOR: Final = text(
    """
    WITH nearest AS (
        SELECT c.section, c.chunk_index, c.page, c.content,
               c.embedding <=> CAST(:embedding AS vector) AS distance
        FROM code_chunks AS c
        ORDER BY c.embedding <=> CAST(:embedding AS vector)
        LIMIT :limit
    )
    SELECT section, page, content FROM nearest ORDER BY distance, section, chunk_index
    """
)
# plainto_tsquery quotes every lexeme and joins them with " & "; a lexeme never holds a
# space, so " | " in its place is the OR of the same lexemes. A query of stop words only
# gives an empty tsquery, which matches nothing.
_TEXT: Final = text(
    """
    WITH q AS (
        SELECT CAST(replace(CAST(plainto_tsquery('english', :query) AS text), ' & ', ' | ')
                    AS tsquery) AS query
    )
    SELECT c.section, c.page, c.content
    FROM code_chunks AS c
    CROSS JOIN q
    WHERE c.content_tsv @@ q.query
    ORDER BY ts_rank_cd(c.content_tsv, q.query) DESC, c.section, c.chunk_index
    LIMIT :limit
    """
)
_EMBED_MODELS: Final = text(
    "SELECT DISTINCT embed_model FROM corpus_documents WHERE kind = 'code' ORDER BY embed_model"
)
_TITLES: Final = text(
    "SELECT section_key, title, page_start, page_end FROM code_sections "
    "WHERE section_key = ANY(:keys)"
)


class CorpusMismatchError(RuntimeError):
    """The corpus cannot be searched with the configured embedding model."""


def check_embed_model(connection: Connection, tag: str) -> str:
    """The pinned embedding model (``tag@sha256:...``), once every code document was
    embedded with it: a query embedded by another model lands nowhere near the
    chunks. Raises ``CorpusMismatchError`` otherwise, or when the corpus is empty."""
    pinned = pinned_embedding(tag)
    if pinned is None:
        raise CorpusMismatchError(f"{tag} is not pinned as an embedding model (agents/models.json)")
    models = [row[0] for row in connection.execute(_EMBED_MODELS)]
    if not models:
        raise CorpusMismatchError("the corpus is empty: make corpus-load")
    if models != [pinned]:
        raise CorpusMismatchError(
            f"the corpus was embedded with {', '.join(map(str, models))}, not {pinned}: "
            "make corpus-load"
        )
    return pinned


class Step(StrEnum):
    EXACT = "exact"
    VECTOR = "vector"
    TEXT = "text"


WEIGHTS: Final[Mapping[Step, float]] = {Step.EXACT: EXACT_WEIGHT, Step.VECTOR: 1.0, Step.TEXT: 1.0}


@dataclass(frozen=True, slots=True)
class Hit:
    """One section, as the fused ranking places it."""

    key: str
    title: str
    page_start: int
    page_end: int
    score: float
    ranks: Mapping[Step, int]  # the section's rank in each step that found it, from 1
    page: int  # the best chunk's
    snippet: str  # the best chunk's text


@dataclass(frozen=True, slots=True)
class _Found:
    """A step's sections, best first, each with its best chunk."""

    keys: list[str] = field(default_factory=list)
    chunks: dict[str, tuple[int, str]] = field(default_factory=dict)

    @classmethod
    def of(cls, rows: Iterable[Sequence[object]]) -> "_Found":
        found = cls()
        for key, page, content in rows:
            if isinstance(key, str) and key not in found.chunks:
                found.keys.append(key)
                found.chunks[key] = (int(str(page)), str(content))
        return found


def _key_order(key: str) -> tuple[int, ...]:
    """Section numbers in numeric order: AC 28-301.1.2 before AC 28-301.1.10."""
    _, _, number = key.partition("-")
    return tuple(int(part) for part in number.split(".") if part.isdigit())


def query_keys(query: str) -> list[str]:
    """The corpus keys the query names, in its order."""
    return [ref.key for ref in find_sections(query) if ref.in_corpus]


def fuse(found: Mapping[Step, _Found]) -> list[tuple[str, float, dict[Step, int]]]:
    """Reciprocal rank fusion of the steps' sections: (key, score, ranks), best first;
    a tie goes to the key in numeric order."""
    scores: dict[str, float] = {}
    ranks: dict[str, dict[Step, int]] = {}
    for step, step_found in found.items():
        for rank, key in enumerate(step_found.keys, start=1):
            scores[key] = scores.get(key, 0.0) + WEIGHTS[step] / (RRF_K + rank)
            ranks.setdefault(key, {})[step] = rank
    order = sorted(scores, key=lambda key: (-scores[key], key[:3], _key_order(key)))
    return [(key, scores[key], ranks[key]) for key in order]


class Retriever:
    """Searches the corpus on ``connection``; ``embed_query`` embeds a query for the
    vector step (``Embedder.embed_query``, or a test's own)."""

    def __init__(
        self, connection: Connection, embed_query: Callable[[str], Sequence[float]]
    ) -> None:
        self._connection = connection
        self._embed_query = embed_query

    def exact(self, query: str) -> _Found:
        keys = query_keys(query)
        if not keys:
            return _Found()
        rows = self._connection.execute(_EXACT, {"keys": keys})
        found = {str(key): (int(page), str(content)) for key, page, content in rows}

        def order(key: str) -> tuple[int, int, tuple[int, ...]]:
            # The query's own order; within one key, the key before its descendants.
            named = next(
                i for i, wanted in enumerate(keys) if key == wanted or key.startswith(f"{wanted}.")
            )
            return named, key.count(".") - keys[named].count("."), _key_order(key)

        result = _Found()
        for key in sorted(found, key=order):
            result.keys.append(key)
            result.chunks[key] = found[key]
        return result

    def vector(self, query: str) -> _Found:
        embedding = "[" + ",".join(repr(float(x)) for x in self._embed_query(query)) + "]"
        rows = self._connection.execute(_VECTOR, {"embedding": embedding, "limit": VECTOR_LIMIT})
        return _Found.of(rows)

    def words(self, query: str) -> _Found:
        rows = self._connection.execute(_TEXT, {"query": query, "limit": TEXT_LIMIT})
        return _Found.of(rows)

    def search(self, query: str, *, limit: int = DEFAULT_LIMIT, exact: bool = True) -> list[Hit]:
        """The ``limit`` best sections for ``query``; ``exact=False`` leaves the exact step
        out, to measure what the other two find alone."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        if not query.strip():
            return []
        found: dict[Step, _Found] = {}
        if exact:
            found[Step.EXACT] = self.exact(query)
        found[Step.VECTOR] = self.vector(query)
        found[Step.TEXT] = self.words(query)
        fused = fuse(found)[:limit]
        if not fused:
            return []
        titles = {
            row.section_key: row
            for row in self._connection.execute(_TITLES, {"keys": [key for key, _, _ in fused]})
        }
        hits = []
        for key, score, ranks in fused:
            best = min(ranks, key=lambda step: (ranks[step], list(Step).index(step)))
            page, snippet = found[best].chunks[key]
            row = titles[key]
            hits.append(
                Hit(key, row.title, row.page_start, row.page_end, score, ranks, page, snippet)
            )
        return hits


def describe(hit: Hit, *, snippet_chars: int = 240) -> str:
    """One hit in a few lines of plain text: key, title, pages, steps, the best chunk."""
    pages = (
        f"page {hit.page_start}"
        if hit.page_start == hit.page_end
        else f"pages {hit.page_start}-{hit.page_end}"
    )
    steps = ", ".join(f"{step} #{rank}" for step, rank in hit.ranks.items())
    snippet = " ".join(hit.snippet.split())
    if len(snippet) > snippet_chars:
        snippet = snippet[: snippet_chars - 3].rstrip() + "..."
    return f"{hit.key} {hit.title} ({pages}; {steps})\n  p. {hit.page}: {snippet}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agents.retrieval",
        description="Search the code corpus by section number, meaning and words.",
    )
    parser.add_argument("query", help="a section number, a violation's text or a question")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="sections to show")
    parser.add_argument("--no-exact", action="store_true", help="leave out the exact key step")
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    settings = Settings()
    engine = create_engine(settings.database_url)
    try:
        with (
            ollama.client(settings, timeout=EMBED_TIMEOUT) as http,
            engine.connect() as connection,
        ):
            check_embed_model(connection, settings.agents_embed_model)
            retriever = Retriever(connection, Embedder(settings, http).embed_query)
            hits = retriever.search(args.query, limit=args.limit, exact=not args.no_exact)
    except CorpusMismatchError as error:
        print(f"corpus-search: {error}")
        return 1
    finally:
        engine.dispose()
    if not hits:
        print("corpus-search: no section found (is the corpus loaded? make corpus-load)")
        return 1
    for rank, hit in enumerate(hits, start=1):
        print(f"{rank:2}. {describe(hit)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
