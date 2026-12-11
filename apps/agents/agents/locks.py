"""The advisory lock that keeps Track 6's heavy work apart, one job at a time.

Loading the corpus, OCR'ing deeds and generating a report each take the CPU and much
of the memory for minutes. Each takes ``HEAVY_WORK`` first, with
``pg_try_advisory_lock``, and gives it back when it is done. The lock belongs to the
database session, so it is given back too when the process dies and its connection
closes. Nobody waits for it: a loader that finds it taken says "deferred: worker busy"
and exits, so ``docker compose up --wait`` never waits for a report.
"""

import contextlib
from collections.abc import Iterator
from typing import Final

from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

# Any bigint that nothing else in this database uses as an advisory lock key.
HEAVY_WORK: Final = 6_020_260_001


@contextlib.contextmanager
def try_lock(connection: Connection, key: int = HEAVY_WORK) -> Iterator[bool]:
    """Take the lock if it is free. Yields whether it was taken, and gives it back at
    the end. The connection's work commits on its own, before and after."""
    taken = bool(
        connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar_one()
    )
    connection.commit()
    try:
        yield taken
    finally:
        if taken:
            try:
                if connection.in_transaction():
                    connection.rollback()
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                connection.commit()
            except SQLAlchemyError:
                # The session ends with its connection, and gives the lock back: never
                # let a pool keep a connection that may still hold it.
                with contextlib.suppress(SQLAlchemyError):
                    connection.invalidate()
