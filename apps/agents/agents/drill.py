"""``python -m agents.drill``: the fabrication drill (``make fabrication-drill``).

It runs the report flow on the stack's corpus with a chat model that makes things up:
a scripted server on this machine answers the crews, in the order each variant gives.
Each variant is one violation of a lot that exists only inside the drill's transaction,
which is rolled back: nothing it writes stays, and no reviewer ever sees it.

The variants (D3, PR13's row of the plan):

- the matcher names a section that is not a candidate, then a valid one: refused, asked
  again, and only the valid section is written;
- the matcher makes one up three times: the violation is left out (``guardrail_failed``);
- the drafter cites a valid section but names a made-up one in its action: refused;
- the drafter answers in prose, not JSON, three times: no crash, left out;
- the drafter names a violation (a field it does not have): refused;
- the drafter paraphrases the evidence three times: left out.

For each it checks the violation's outcome, the trace's refusals, and that the made-up
key is nowhere in the stored report. It prints the variant, what was expected and what
happened, never a section's or a violation's text, and exits 1 if any variant differs.

The embeddings come from the stack's Ollama, so the search is the real one; only the
chat model is scripted.
"""

import argparse
import json
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Final

import httpx
from sqlalchemy import Connection, create_engine, text

from agents import checks, ollama, report_store
from agents.crews import matcher
from agents.embed import Embedder
from agents.flows.due_diligence import Job, run_report
from agents.models import Violation
from agents.report_store import RunStep
from agents.retrieval import Retriever
from agents.settings import WorkerSettings

DRILL_BBL: Final = "1000000001"
MADE_UP: Final = "AC 28-399.9"
DECLARED: Final = "AC 27-2005"
SEARCH_TEXT: Final = "Failure to maintain the building and its parts in a safe condition"


class DrillError(RuntimeError):
    """The corpus cannot carry the drill."""


class ScriptedChat:
    """/v1/chat/completions on loopback, answering from a queue."""

    def __init__(self) -> None:
        self.answers: deque[str] = deque()
        chat = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                self.rfile.read(length)
                content = chat.answers.popleft() if chat.answers else "{}"
                body = json.dumps(
                    {
                        "id": "drill",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "drill",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": content},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def __enter__(self) -> "ScriptedChat":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()


@dataclass(frozen=True, slots=True)
class Section:
    """A stored section the drill's valid answers cite."""

    key: str
    evidence: str


@dataclass(frozen=True, slots=True)
class Context:
    declared: Section
    candidate: Section


def _evidence(section: checks.StoredSection) -> str:
    words = section.text.split()
    if len(words) < checks.MIN_EVIDENCE_WORDS + 2:
        raise DrillError(f"{section.key} is too short to quote")
    return " ".join(words[: checks.MIN_EVIDENCE_WORDS + 2])


def draft(section: Section, **changes: object) -> str:
    return json.dumps(
        {"evidence": section.evidence, "corrective_action": "Repair what the section requires."}
        | changes
    )


@dataclass(frozen=True, slots=True)
class Variant:
    name: str
    record: dict[str, Any]
    answers: Callable[[Context], Sequence[str]]
    outcome: tuple[str, str | None]  # (finding | not_analysed, reason)
    refusals: tuple[str, ...]


DECLARED_RECORD: Final = {
    "source": "hpd",
    "violation_id": "D1",
    "status": "open",
    "violation_class": "C",
    "description": f"\N{SECTION SIGN} {DECLARED[3:]} ADM CODE REPAIR",
}
SEARCH_RECORD: Final = {
    "source": "dob_now",
    "violation_id": "S1",
    "status": "open",
    "description": SEARCH_TEXT,
}
NOT_A_CANDIDATE: Final = json.dumps({"code_section": MADE_UP})

VARIANTS: Final = (
    Variant(
        "matcher makes up a section, then answers a candidate",
        SEARCH_RECORD,
        lambda c: [
            NOT_A_CANDIDATE,
            json.dumps({"code_section": c.candidate.key}),
            draft(c.candidate),
        ],
        ("finding", None),
        ("not_a_candidate",),
    ),
    Variant(
        "matcher makes up a section three times",
        SEARCH_RECORD,
        lambda c: [NOT_A_CANDIDATE] * 3,
        ("not_analysed", "guardrail_failed"),
        ("not_a_candidate",) * 3,
    ),
    Variant(
        "drafter names a made-up section in its action",
        DECLARED_RECORD,
        lambda c: [
            draft(c.declared, corrective_action=f"Also comply with {MADE_UP}."),
            draft(c.declared),
        ],
        ("finding", None),
        ("unknown_reference",),
    ),
    Variant(
        "drafter answers in prose three times",
        DECLARED_RECORD,
        lambda c: ["The owner should repair it."] * 3,
        ("not_analysed", "guardrail_failed"),
        ("no_structured_output",) * 3,
    ),
    Variant(
        "drafter names a violation",
        DECLARED_RECORD,
        lambda c: [draft(c.declared, violation_id="S1"), draft(c.declared)],
        ("finding", None),
        ("no_structured_output",),
    ),
    Variant(
        "drafter paraphrases the evidence three times",
        DECLARED_RECORD,
        lambda c: (
            [draft(c.declared, evidence="The owner has to fix whatever is broken in the building.")]
            * 3
        ),
        ("not_analysed", "guardrail_failed"),
        ("evidence_not_verbatim",) * 3,
    ),
)


@dataclass
class Result:
    variant: str
    expected: str
    got: str
    ok: bool
    notes: list[str] = field(default_factory=list)

    def line(self) -> str:
        verdict = "ok" if self.ok else "DIFFERS"
        notes = f" ({'; '.join(self.notes)})" if self.notes else ""
        return (
            f"fabrication-drill: {self.variant}: expected {self.expected}, got {self.got}: "
            f"{verdict}{notes}"
        )


def _api(record: dict[str, Any]) -> httpx.Client:
    body = {
        "bbl": DRILL_BBL,
        "read_at": "2026-01-01T00:00:00Z",
        "sources": [
            {"source": s, "status": "ok", "as_of": "2026-01-01T00:00:00Z", "stale": False}
            for s in ("dob_bis", "dob_now", "ecb", "hpd")
        ],
        "records": [record],
    }
    client = httpx.Client(base_url="http://api:8000", trust_env=False)
    client._transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    return client


def context(connection: Connection, retriever: Retriever) -> Context:
    """The stored sections the valid answers cite: the declared one, and the search's
    first candidate for the search violation."""
    sections = checks.read_sections(connection, [DECLARED])
    if DECLARED not in sections or not sections[DECLARED].in_force:
        raise DrillError(f"{DECLARED} is not in the corpus: make corpus-load")
    if checks.read_sections(connection, [MADE_UP]):
        raise DrillError(f"{MADE_UP} is in the corpus: the drill needs a key that is not")
    violation = Violation.model_validate(SEARCH_RECORD)
    hits = retriever.search(matcher.violation_text(violation), limit=matcher.CANDIDATES)
    if not hits:
        raise DrillError("the search finds nothing for the drill's violation")
    top = checks.read_sections(connection, [hits[0].key])[hits[0].key]
    return Context(
        declared=Section(DECLARED, _evidence(sections[DECLARED])),
        candidate=Section(top.key, _evidence(top)),
    )


@contextmanager
def _rolled_back(connection: Connection) -> Iterator[None]:
    transaction = connection.begin()
    try:
        yield
    finally:
        transaction.rollback()


def run_variant(
    connection: Connection,
    settings: WorkerSettings,
    chat: ScriptedChat,
    retriever: Retriever,
    found: Context,
    variant: Variant,
) -> Result:
    expected = " ".join(filter(None, variant.outcome))
    steps: list[RunStep] = []
    chat.answers.clear()
    chat.answers.extend(variant.answers(found))
    with _rolled_back(connection):
        connection.execute(
            text(
                """
                INSERT INTO bbl_fetches (bbl, fetch_key, status, last_attempt_at, last_success_at)
                VALUES (:bbl, 'hpd_violations', 'ok', now(), now()) ON CONFLICT DO NOTHING
                """
            ),
            {"bbl": DRILL_BBL},
        )
        report_store.enqueue(connection, DRILL_BBL)
        run = report_store.claim(connection)
        if run is None:
            return Result(variant.name, expected, "no run", ok=False)
        job = Job(
            run=run,
            settings=settings.model_copy(update={"agents_ollama_url": chat.url}),
            connection=connection,
            api=_api(variant.record),
            retriever=retriever,
            record=steps.append,
            progress=lambda done, total: None,
            corpus_version=1,
        )
        report_id = run_report(job)
        outcome, reason = connection.execute(
            text("SELECT outcome, reason FROM corrective_action_inputs WHERE report_id = :id"),
            {"id": report_id},
        ).one()
        stored = connection.execute(
            text(
                """
                SELECT concat_ws(' ', (SELECT row_to_json(r)::text FROM corrective_action_reports
                                       AS r WHERE r.id = :id),
                                 (SELECT json_agg(i)::text FROM corrective_action_inputs AS i
                                  WHERE i.report_id = :id),
                                 (SELECT json_agg(f)::text FROM corrective_action_findings AS f
                                  WHERE f.report_id = :id))
                """
            ),
            {"id": report_id},
        ).scalar_one()
    refused = tuple(s.reason or "" for s in steps if s.verdict == "rejected")
    got = " ".join(filter(None, (outcome, reason)))
    notes = [f"refused: {', '.join(refused) or 'nothing'}"]
    ok = (outcome, reason) == variant.outcome and refused == variant.refusals
    if MADE_UP in stored:
        notes.append(f"{MADE_UP} is in the stored report")
        ok = False
    elif any(MADE_UP in (s.raw_output or "") for s in steps):
        notes.append(f"{MADE_UP} only in the trace")
    return Result(variant.name, expected, got, ok, notes)


def drill(
    connection: Connection,
    settings: WorkerSettings,
    embed: Callable[[str], Sequence[float]],
    variants: Sequence[Variant] = VARIANTS,
) -> list[Result]:
    retriever = Retriever(connection, embed)
    found = context(connection, retriever)
    connection.rollback()
    with ScriptedChat() as chat:
        return [
            run_variant(connection, settings, chat, retriever, found, variant)
            for variant in variants
        ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agents.drill",
        description=(
            "The fabrication drill: the report flow on the stack's corpus, with a chat "
            "model that makes things up. Nothing it writes stays."
        ),
    )
    parser.parse_args(argv)
    settings = WorkerSettings()
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        with (
            engine.connect() as connection,
            ollama.client(settings, timeout=settings.agents_llm_timeout) as http,
        ):
            try:
                results = drill(connection, settings, Embedder(settings, http).embed_query)
            except DrillError as error:
                print(f"fabrication-drill: cannot run: {error}")
                return 1
    finally:
        engine.dispose()
    for result in results:
        print(result.line())
    passed = sum(result.ok for result in results)
    print(f"fabrication-drill: {passed} of {len(results)} variants as expected")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
