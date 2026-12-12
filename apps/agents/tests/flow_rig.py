"""A lot, its violations and a stack for the flow and worker tests.

The corpus is tests/search_corpus.py's, in the loaders' database. The API is an
``httpx.MockTransport`` that serves the lot's records; Ollama is the fake, which
answers the crews in the order the test queues its answers.

The lot has four violations, in the order the flow takes them:

- hpd 1001, class C, open, names "§ 27-2005": declared (AC 27-2005), the drafter only;
- ecb 3003, a balance due, names the 1968 code's 27-127: law_not_in_corpus (ac27_other);
- hpd 1004, class B, closed: closed;
- dob_now 2002, open, names no section: the search, the matcher and the drafter.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import Connection, Engine

from agents import report_store
from agents.flows.due_diligence import Job
from agents.report_store import Run
from agents.retrieval import Retriever
from agents.settings import WorkerSettings
from agents.violations import api_client
from tests import search_corpus
from tests.fake_ollama import FakeOllama, chat_completion
from tests.report_rows import BBL, fetched

TOKEN = "agents-test-token"
HPD_DECLARED = {
    "source": "hpd",
    "violation_id": "1001",
    "issued_date": "2026-10-01",
    "status": "open",
    "description": "\N{SECTION SIGN} 27-2005 ADM CODE REPAIR THE BROKEN PLASTER IN THE HALL",
    "violation_class": "C",
}
ECB_1968 = {
    "source": "ecb",
    "violation_id": "3003",
    "issued_date": "2026-09-01",
    "status": "open",
    "description": "FAILURE TO MAINTAIN BOILER",
    "balance_due": "100.00",
    "law_texts": ["27-127                    FAILURE TO MAINTAIN BOILER"],
}
HPD_CLOSED = {
    "source": "hpd",
    "violation_id": "1004",
    "issued_date": "2020-01-01",
    "status": "closed",
    "description": "\N{SECTION SIGN} 27-2005 ADM CODE PAINT",
    "violation_class": "B",
}
DOB_NOW_SEARCH = {
    "source": "dob_now",
    "violation_id": "2002",
    "issued_date": "2026-08-01",
    "status": "open",
    "description": "Failure to maintain the building and all other structures in a safe condition",
    "violation_type": "FAILURE TO MAINTAIN",
}
RECORDS = (HPD_DECLARED, ECB_1968, HPD_CLOSED, DOB_NOW_SEARCH)

# Answers that pass the checks.
DRAFT_2005 = {
    "evidence": "Duties of owner. The owner shall keep the premises in repair.",
    "corrective_action": "Repair the broken plaster in the hall.",
}
MATCH_301 = {"code_section": "AC 28-301.1"}
DRAFT_301 = {
    "evidence": "All buildings and all parts thereof and all other structures shall be maintained",
    "corrective_action": "Make the building safe: repair what makes it unsafe.",
}


def answer(body: object) -> Any:
    """The fake's /v1/chat/completions answer carrying ``body`` (JSON, or text as is)."""
    return chat_completion(body if isinstance(body, str) else json.dumps(body))


def records_body(records: Sequence[dict[str, Any]] = RECORDS, bbl: str = BBL) -> dict[str, Any]:
    sources = [
        {"source": s, "status": "ok", "as_of": "2026-12-10T14:03:11Z", "stale": False}
        for s in ("dob_bis", "dob_now", "ecb", "hpd")
    ]
    return {
        "bbl": bbl,
        "read_at": "2026-12-11T09:30:00Z",
        "sources": sources,
        "records": [
            {
                "bin": None,
                "issued_date": None,
                "status": None,
                "description": None,
                "violation_type": None,
                "violation_class": None,
                "penalty_imposed": None,
                "balance_due": None,
                "law_texts": [],
                "ecb_violation_number": None,
            }
            | record
            for record in records
        ],
    }


@dataclass
class FakeApi:
    """The API's violation-records route, as the agents see it."""

    records: Sequence[dict[str, Any]] = RECORDS
    status: int = 200
    seen: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.headers.get("X-Agents-Token") != TOKEN:
            return httpx.Response(401, json={"error": {"code": "unauthorized"}})
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": "not_found"}})
        bbl = request.url.path.split("/")[2]
        return httpx.Response(200, json=records_body(self.records, bbl))

    def client(self) -> httpx.Client:
        client = api_client("http://api:8000", TOKEN)
        client._transport = httpx.MockTransport(self.handle)
        return client


def worker_settings(
    fake: FakeOllama, database: WorkerSettings | Any, **changes: Any
) -> WorkerSettings:
    defaults = WorkerSettings.model_fields
    # The judge is off unless a test turns it on: its calls would take the answers the
    # tests queue for the matcher and the drafter.
    changes = {"agents_judge_model": ""} | changes
    return WorkerSettings(
        _env_file=None,
        agents_ollama_url=fake.url,
        agents_llm_model=defaults["agents_llm_model"].default,
        agents_embed_model=defaults["agents_embed_model"].default,
        agents_api_token=TOKEN,
        agents_worker_name="agents-test",
        postgres_host=database.postgres_host,
        postgres_port=database.postgres_port,
        postgres_db=database.postgres_db,
        postgres_user=database.postgres_user,
        postgres_password=database.postgres_password,
        **changes,
    )


def lot(engine: Engine) -> None:
    """The corpus, and the lot's violations fetched once."""
    search_corpus.load(engine)
    with engine.begin() as connection:
        fetched(connection)


def queued_run(engine: Engine) -> Run:
    with engine.begin() as connection:
        report_store.enqueue(connection, BBL)
        run = report_store.claim(connection)
    if run is None:
        raise AssertionError("no run claimed")
    return run


@dataclass
class Trace:
    steps: list[report_store.RunStep] = field(default_factory=list)
    progress: list[tuple[int, int]] = field(default_factory=list)


def job(
    run: Run,
    settings: WorkerSettings,
    connection: Connection,
    api: httpx.Client,
    trace: Trace,
    clock: Callable[[], float] | None = None,
) -> Job:
    made = Job(
        run=run,
        settings=settings,
        connection=connection,
        api=api,
        retriever=Retriever(connection, search_corpus.embed),
        record=trace.steps.append,
        progress=lambda done, total: trace.progress.append((done, total)),
        corpus_version=1,
    )
    if clock is not None:
        made.clock = clock
    return made
