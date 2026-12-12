"""Retrieval on the golden set (evals/golden/retrieval.jsonl): recall@1/5/10 and MRR.

Run in the stack, with the corpus loaded (``make eval-retrieval``):

    python -m evals.retrieval

Before anything is scored, every expected key is looked up in code_sections, as the
plan asks (D8). The set itself never changes; a key the corpus cannot return is left
out of scoring by one rule, and every such key is printed:

- missing: neither the key nor a descendant is in code_sections;
- not in force: it is there, but neither it nor a descendant has chunks (a repealed
  section).

A query keeps its other expected keys; a query left with none is not scored, and is
printed too. A hit is an expected key or a descendant of one (evals/metrics.py).

Each query is searched as ``Retriever.search`` searches it (top ``DEPTH``), and each
number variant once more without the exact step, which shows what the vector and text
steps find for a number alone. Number variants whose form the key parser does not read
(agents/sections.py) are counted: for those the exact step adds nothing.

The scores print as a table, then as ``eval-json:`` lines, one JSON object each: one
per query (id, kind, ranks) and one per kind and run. No query text is printed.
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from sqlalchemy import Connection, create_engine, text

from agents import ollama
from agents.embed import Embedder
from agents.retrieval import (
    EMBED_TIMEOUT,
    CorpusMismatchError,
    Retriever,
    check_embed_model,
    query_keys,
)
from agents.settings import Settings
from evals.golden import QueryKind, RetrievalQuery, load_retrieval
from evals.metrics import RECALL_AT, RetrievalScore, first_hit, is_hit, score_by_kind

DEPTH: Final = max(RECALL_AT)
NO_EXACT: Final = "number_variant_no_exact"

_SECTIONS: Final = text(
    """
    SELECT s.section_key,
           EXISTS (SELECT 1 FROM code_chunks AS c WHERE c.section = s.section_key) AS in_force
    FROM code_sections AS s
    """
)


class KeyStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"
    NOT_IN_FORCE = "not in force"


def key_status(key: str, sections: Mapping[str, bool]) -> KeyStatus:
    """Whether the corpus can return ``key``, given every section key and whether it is
    in force: the key itself or one of its descendants."""
    found = [in_force for other, in_force in sections.items() if is_hit((key,), other)]
    if not found:
        return KeyStatus.MISSING
    return KeyStatus.OK if any(found) else KeyStatus.NOT_IN_FORCE


@dataclass(frozen=True, slots=True)
class Exclusion:
    key: str
    status: KeyStatus
    queries: tuple[str, ...]  # the ids of the queries that expect it


@dataclass(frozen=True, slots=True)
class Scoped:
    """The set as it is scored: queries with only the keys the corpus can return."""

    queries: list[RetrievalQuery]
    exclusions: list[Exclusion]
    dropped: list[str]  # ids of the queries left with no expected key


def scope(queries: Sequence[RetrievalQuery], sections: Mapping[str, bool]) -> Scoped:
    expected = sorted({key for query in queries for key in query.expected})
    statuses = {key: key_status(key, sections) for key in expected}
    exclusions = [
        Exclusion(key, status, tuple(q.id for q in queries if key in q.expected))
        for key, status in statuses.items()
        if status is not KeyStatus.OK
    ]
    kept: list[RetrievalQuery] = []
    dropped: list[str] = []
    for query in queries:
        keys = tuple(key for key in query.expected if statuses[key] is KeyStatus.OK)
        if keys:
            kept.append(query.model_copy(update={"expected": keys}))
        else:
            dropped.append(query.id)
    return Scoped(kept, exclusions, dropped)


@dataclass(frozen=True, slots=True)
class QueryResult:
    id: str
    kind: QueryKind
    rank: int | None
    rank_no_exact: int | None  # number variants only
    parsed: bool | None  # number variants only: whether the parser read an expected key


@dataclass
class Report:
    results: list[QueryResult] = field(default_factory=list)

    def scores(self) -> dict[str, RetrievalScore]:
        scores = score_by_kind((r.kind.value, r.rank) for r in self.results)
        variants = [r.rank_no_exact for r in self.results if r.kind is QueryKind.NUMBER_VARIANT]
        if variants:
            scores[NO_EXACT] = score_by_kind(("x", rank) for rank in variants)["x"]
        return scores

    def unparsed(self) -> list[str]:
        return [r.id for r in self.results if r.parsed is False]


Search = Callable[[str, bool], Sequence[str]]  # (query, exact) -> keys, best first


def evaluate(queries: Iterable[RetrievalQuery], search: Search) -> Report:
    report = Report()
    for query in queries:
        rank = first_hit(query.expected, search(query.query, True))
        rank_no_exact: int | None = None
        parsed: bool | None = None
        if query.kind is QueryKind.NUMBER_VARIANT:
            rank_no_exact = first_hit(query.expected, search(query.query, False))
            parsed = any(is_hit(query.expected, key) for key in query_keys(query.query))
        report.results.append(QueryResult(query.id, query.kind, rank, rank_no_exact, parsed))
    return report


def _row(name: str, score: RetrievalScore) -> str:
    recall = "  ".join(f"{score.recall[k]:6.3f}" for k in RECALL_AT)
    return f"{name:26} {score.queries:7}  {recall}  {score.mrr:6.3f}"


def lines(scoped: Scoped, report: Report) -> list[str]:
    """What the eval prints, without its prefix."""
    out = [
        f"excluded: {e.key} ({e.status}), expected by {', '.join(e.queries)}"
        for e in scoped.exclusions
    ]
    out += [f"not scored: {query_id} (no expected key left)" for query_id in scoped.dropped]
    unparsed = report.unparsed()
    variants = sum(1 for r in report.results if r.kind is QueryKind.NUMBER_VARIANT)
    out.append(
        f"number variants the key parser does not read: {len(unparsed)} of {variants}"
        + (f" ({', '.join(unparsed)})" if unparsed else "")
    )
    recall = "  ".join(f"{f'R@{k}':>6}" for k in RECALL_AT)
    out.append(f"{'kind':26} {'queries':>7}  {recall}  {'MRR':>6}")
    out += [_row(name, score) for name, score in report.scores().items()]
    return out


def json_lines(scoped: Scoped, report: Report) -> list[str]:
    records: list[dict[str, object]] = [
        {"excluded": e.key, "status": e.status.value, "queries": list(e.queries)}
        for e in scoped.exclusions
    ]
    records += [
        {
            "query": r.id,
            "kind": r.kind.value,
            "rank": r.rank,
            "rank_no_exact": r.rank_no_exact,
            "parsed": r.parsed,
        }
        for r in report.results
    ]
    records += [
        {
            "kind": name,
            "queries": score.queries,
            **{f"recall@{k}": round(score.recall[k], 4) for k in RECALL_AT},
            "mrr": round(score.mrr, 4),
        }
        for name, score in report.scores().items()
    ]
    return [json.dumps(record, sort_keys=True) for record in records]


def sections(connection: Connection) -> dict[str, bool]:
    """Every section key, and whether it is in force."""
    rows = connection.execute(_SECTIONS)
    return {str(key): bool(in_force) for key, in_force in rows}


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m evals.retrieval",
        description="Recall@k and MRR of the code search on the golden set (corpus loaded).",
    ).parse_args(argv)
    queries = load_retrieval()
    settings = Settings()
    engine = create_engine(settings.database_url)
    try:
        with (
            ollama.client(settings, timeout=EMBED_TIMEOUT) as http,
            engine.connect().execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            ) as connection,
        ):
            check_embed_model(connection, settings.agents_embed_model)
            scoped = scope(queries, sections(connection))
            retriever = Retriever(connection, Embedder(settings, http).embed_query)

            def search(query: str, exact: bool) -> list[str]:
                return [hit.key for hit in retriever.search(query, limit=DEPTH, exact=exact)]

            report = evaluate(scoped.queries, search)
    except CorpusMismatchError as error:
        print(f"eval-retrieval: {error}")
        return 1
    finally:
        engine.dispose()
    for line in lines(scoped, report):
        print(f"eval-retrieval: {line}")
    for line in json_lines(scoped, report):
        print(f"eval-json: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
