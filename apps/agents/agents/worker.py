"""``python -m agents.worker``: the report worker. It takes runs from the queue, one at a
time, and writes their reports (D14).

Every ``POLL`` seconds it:

1. ends the runs whose worker stopped beating (``worker_lost``);
2. checks that it can work offline: the API token is set, the chat and embedding
   models are pulled with their pinned digests (``agents.preflight``), and every pinned
   code document is loaded, as corpus-load would load it. Until then it says
   ``setup_incomplete`` with the reason, and the runs wait in the queue;
3. takes the heavy-work lock (agents/locks.py), which corpus-load and deeds-ocr take
   too, so they never overlap: while either holds it, the worker waits;
4. claims the oldest queued run (``FOR UPDATE SKIP LOCKED``) and runs the flow
   (agents/flows/due_diligence.py). While it works, it beats every ``HEARTBEAT``
   seconds, counts progress after each violation and keeps the trace, on a connection
   of its own that commits each time. The report and the run's end commit together.

A run that fails ends with a code (``api_unavailable``, ``nothing_to_analyse``,
``model_call_failed``, ``internal_error``...). The worker prints run ids, counts and codes,
never violation or model text.

``agents_worker_status`` holds its state for the API: ``ready``, ``busy`` or
``setup_incomplete`` with a reason. A file (``HEALTH_FILE``) is touched on each beat for
the container's health check (``--health``).
"""

import argparse
import contextlib
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import Final, Literal

from sqlalchemy import Connection, Engine, create_engine

from agents import ollama, preflight, report_store
from agents.crews.guardrails import ModelCallError
from agents.embed import Embedder
from agents.flows.due_diligence import Job, RunFailedError, run_report
from agents.locks import try_lock
from agents.prompts import RUBRIC_VERSION
from agents.report_store import Run, RunStep
from agents.retrieval import Retriever
from agents.settings import WorkerSettings
from agents.violations import api_client

POLL: Final = 5.0
HEARTBEAT: Final = 15.0
# The health check's file, and how old it may be.
HEALTH_FILE: Final = Path(os.environ.get("AGENTS_HEALTH_FILE", "/var/lib/agents/worker.alive"))
HEALTH_MAX_AGE: Final = 60.0

State = Literal["ready", "busy", "setup_incomplete"]


def corpus_version() -> int:
    from pipelines.corpus.manifest import load_manifest

    return load_manifest().corpus_version


def setup_problem(settings: WorkerSettings, connection: Connection) -> str | None:
    """Why the worker cannot take a run now, as a code; None when it can."""
    if settings.agents_api_token is None or not settings.agents_api_token.get_secret_value():
        return "api_token_missing"
    with ollama.client(settings) as http:
        problems = preflight.check(settings, http)
    if problems:
        return problems[0].code
    # Docling is imported here only: the loader's fingerprint names its version.
    from pipelines.corpus.load_code import all_current, pinned_embed_model
    from pipelines.corpus.manifest import load_manifest

    embed_model = pinned_embed_model(settings)
    if embed_model is None:
        return "model_not_pinned"
    try:
        current = all_current(connection, load_manifest(), embed_model)
    finally:
        connection.rollback()
    return None if current else "corpus_incomplete"


class Side:
    """The worker's second connection: the run's heartbeat, progress and trace, each
    committed at once, from the flow and from the heartbeat thread alike."""

    def __init__(self, engine: Engine, settings: WorkerSettings) -> None:
        self._connection = engine.connect()
        self._lock = threading.Lock()
        self._settings = settings

    def close(self) -> None:
        self._connection.close()

    def _commit(self, work: Callable[[Connection], object]) -> None:
        with self._lock:
            try:
                work(self._connection)
                self._connection.commit()
            except Exception:
                self._connection.rollback()
                raise

    def status(self, state: State, reason: str | None = None) -> None:
        self._commit(
            lambda c: report_store.set_worker_status(
                c,
                self._settings.agents_worker_name,
                state,
                reason=reason if state == "setup_incomplete" else None,
                model=self._settings.agents_llm_model,
                corpus_version=corpus_version(),
                rubric_version=RUBRIC_VERSION,
            )
        )
        touch()

    def beat(self, run_id: int, done: int | None = None, total: int | None = None) -> None:
        self._commit(lambda c: report_store.heartbeat(c, run_id, done=done, total=total))
        touch()

    def record(self, run_id: int) -> Callable[[RunStep], None]:
        return lambda step: self._commit(lambda c: report_store.record_step(c, run_id, step))

    def fail(self, run_id: int, code: str) -> None:
        self._commit(lambda c: report_store.fail(c, run_id, code))

    def fail_lost(self) -> list[int]:
        lost: list[int] = []
        self._commit(lambda c: lost.extend(report_store.fail_lost(c)))
        return lost


def touch(path: Path | None = None) -> None:
    with contextlib.suppress(OSError):
        (path or HEALTH_FILE).touch()


def healthy(path: Path | None = None, max_age: float = HEALTH_MAX_AGE) -> bool:
    try:
        return time.time() - (path or HEALTH_FILE).stat().st_mtime <= max_age
    except OSError:
        return False


@contextlib.contextmanager
def beating(side: Side, run_id: int, every: float = HEARTBEAT) -> Iterator[None]:
    """A thread that beats for ``run_id`` until the block ends."""
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(every):
            with contextlib.suppress(Exception):
                side.beat(run_id)

    thread = threading.Thread(target=beat, name=f"heartbeat-{run_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=every)


def process(
    connection: Connection,
    side: Side,
    settings: WorkerSettings,
    run: Run,
    say: Callable[[str], None],
) -> str:
    """Run the flow for ``run``. Its outcome: ``succeeded`` or the failure's code."""
    started = time.monotonic()
    side.status("busy")
    token = settings.agents_api_token.get_secret_value() if settings.agents_api_token else ""
    try:
        with (
            beating(side, run.id),
            api_client(settings.agents_api_url, token) as api,
            ollama.client(settings, timeout=settings.agents_llm_timeout) as http,
        ):
            job = Job(
                run=run,
                settings=settings,
                connection=connection,
                api=api,
                retriever=Retriever(connection, Embedder(settings, http).embed_query),
                record=side.record(run.id),
                progress=lambda done, total: side.beat(run.id, done=done, total=total),
                corpus_version=corpus_version(),
            )
            report_id = run_report(job)
            connection.commit()
    except RunFailedError as error:
        outcome = error.code
    except ModelCallError:
        outcome = "model_call_failed"
    except Exception as error:
        say(f"worker: run {run.id}: {type(error).__name__}")
        outcome = "internal_error"
    else:
        say(
            f"worker: run {run.id} for {run.bbl}: succeeded, report {report_id}, "
            f"{time.monotonic() - started:.0f} s"
        )
        return "succeeded"
    connection.rollback()
    side.fail(run.id, outcome)
    say(
        f"worker: run {run.id} for {run.bbl}: failed: {outcome}, {time.monotonic() - started:.0f} s"
    )
    return outcome


@dataclass(frozen=True, slots=True)
class Turn:
    """What one turn did: waited (``idle``), could not work (``setup``, with the reason's
    code), or ran a run (``run``, with its outcome)."""

    kind: Literal["idle", "setup", "run"]
    code: str | None = None


def work_once(
    engine: Engine, side: Side, settings: WorkerSettings, say: Callable[[str], None]
) -> Turn:
    """One turn of the worker."""
    for run_id in side.fail_lost():
        say(f"worker: run {run_id}: failed: worker_lost")
    with engine.connect() as connection:
        problem = setup_problem(settings, connection)
        if problem is not None:
            side.status("setup_incomplete", problem)
            return Turn("setup", problem)
        with try_lock(connection) as taken:
            if not taken:
                side.status("setup_incomplete", "heavy_work_running")
                return Turn("setup", "heavy_work_running")
            with connection.begin():
                run = report_store.claim(connection)
            if run is None:
                side.status("ready")
                return Turn("idle")
            say(f"worker: run {run.id} for {run.bbl}: started")
            outcome = process(connection, side, settings, run, say)
            side.status("ready")
            return Turn("run", outcome)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agents.worker", description="Take report runs from the queue."
    )
    parser.add_argument("--once", action="store_true", help="one turn, then exit")
    parser.add_argument(
        "--health", action="store_true", help="exit 0 if the worker beat within a minute"
    )
    args = parser.parse_args(argv)
    if args.health:
        return 0 if healthy() else 1
    settings = WorkerSettings()
    engine = create_engine(settings.database_url, hide_parameters=True, pool_pre_ping=True)
    side = Side(engine, settings)
    stopping = threading.Event()

    def stop(signum: int, frame: FrameType | None) -> None:
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"worker: {settings.agents_worker_name} up, model {settings.agents_llm_model}")
    said: Turn | None = None
    try:
        while not stopping.is_set():
            try:
                turn = work_once(engine, side, settings, print)
            except Exception as error:
                turn = Turn("setup", f"error {type(error).__name__}")
            if turn.kind != "run" and turn != said:
                print(f"worker: {'waiting for runs' if turn.kind == 'idle' else turn.code}")
                said = turn
            if args.once:
                break
            if turn.kind != "run":
                stopping.wait(POLL)
    finally:
        side.close()
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
