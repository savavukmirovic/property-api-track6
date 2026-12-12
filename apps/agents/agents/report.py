"""``python -m agents.report BBL``: ask for a report from the terminal (``make agents-report``).

It queues a run for the lot, as ``cli``, in the database the worker reads, and waits
for the worker to end it, printing its progress. The queue's rules hold as they do for
the API: one active run per lot, five queued at most, and only for a lot whose
violations were fetched once. It never holds the API's internal token.

Exit codes: 0 when the run succeeded, 1 when it failed or the queue refused it, 2 when
the wait ran out (the run goes on; the worker may still finish it).
"""

import argparse
import re
import sys
import time
from collections.abc import Callable
from typing import Final

from sqlalchemy import Connection, create_engine, text

from agents import report_store
from agents.report_store import QueueError
from agents.settings import Settings

POLL: Final = 5.0
_RUN: Final = text(
    """
    SELECT status, error, progress_done, progress_total FROM corrective_action_runs
    WHERE id = :id
    """
)
_REPORT: Final = text(
    """
    SELECT r.id,
           count(*) FILTER (WHERE i.outcome = 'finding') AS findings,
           count(*) FILTER (WHERE i.outcome = 'not_analysed') AS not_analysed
    FROM corrective_action_reports AS r JOIN corrective_action_inputs AS i ON i.report_id = r.id
    WHERE r.run_id = :id GROUP BY r.id
    """
)
_WORKER: Final = text(
    """
    SELECT state, reason FROM agents_worker_status
    WHERE heartbeat_at > now() - interval '2 minutes' ORDER BY heartbeat_at DESC LIMIT 1
    """
)


def _bbl(value: str) -> str:
    if not re.fullmatch(r"[1-5][0-9]{9}", value):
        raise argparse.ArgumentTypeError("a BBL is 10 digits, the first 1 to 5")
    return value


def wait(
    connection: Connection,
    run_id: int,
    *,
    timeout: float,
    say: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """Wait for the run to end; its exit code."""
    deadline = clock() + timeout
    said = ""
    while True:
        status, error, done, total = connection.execute(_RUN, {"id": run_id}).one()
        connection.rollback()
        line = f"agents-report: run {run_id}: {status}"
        if status == "running" and total is not None:
            line += f", {done}/{total} violations"
        if status == "failed":
            say(f"{line}: {error}")
            return 1
        if status == "succeeded":
            report_id, findings, left = connection.execute(_REPORT, {"id": run_id}).one()
            connection.rollback()
            say(f"{line}: report {report_id}, {findings} findings, {left} not analysed")
            return 0
        if line != said:
            say(line)
            said = line
        if clock() >= deadline:
            say(f"agents-report: stopped waiting; run {run_id} goes on")
            return 2
        sleep(POLL)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agents.report",
        description="Queue a corrective-action report for a lot and wait for it.",
    )
    parser.add_argument("bbl", type=_bbl, help="the lot's 10-digit BBL")
    parser.add_argument(
        "--timeout", type=float, default=7200.0, help="seconds to wait (default 7200)"
    )
    args = parser.parse_args(argv)
    engine = create_engine(Settings().database_url, hide_parameters=True)
    try:
        with engine.connect() as connection:
            try:
                with connection.begin():
                    run_id = report_store.enqueue(connection, args.bbl)
            except QueueError as error:
                print(f"agents-report: refused: {error.refusal.value}")
                return 1
            print(f"agents-report: run {run_id} queued for {args.bbl}")
            worker = connection.execute(_WORKER).one_or_none()
            connection.rollback()
            if worker is None:
                print("agents-report: no worker beat in two minutes: is the agents service up?")
            elif worker.state == "setup_incomplete":
                print(f"agents-report: the worker's setup is incomplete: {worker.reason}")
            return wait(connection, run_id, timeout=args.timeout)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
