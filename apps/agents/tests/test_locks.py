"""The heavy-work lock: one job at a time, and always given back."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import ProgrammingError

from agents.locks import HEAVY_WORK, try_lock


@pytest.fixture
def connections(loader_engine: Engine) -> Iterator[tuple[Connection, Connection]]:
    with loader_engine.connect() as first, loader_engine.connect() as second:
        yield first, second


def free(connection: Connection) -> bool:
    with try_lock(connection) as taken:
        return taken


def test_one_job_holds_it_and_the_next_finds_it_taken(
    connections: tuple[Connection, Connection],
) -> None:
    first, second = connections
    with try_lock(first) as taken:
        assert taken
        assert not first.in_transaction()
        assert not free(second)
    assert free(second)


def test_it_is_given_back_when_the_work_fails(connections: tuple[Connection, Connection]) -> None:
    first, second = connections
    with pytest.raises(RuntimeError), try_lock(first) as taken:
        assert taken
        raise RuntimeError("conversion failed")
    assert free(second)


def test_it_is_given_back_after_a_failed_statement(
    connections: tuple[Connection, Connection],
) -> None:
    first, second = connections
    with try_lock(first):
        with pytest.raises(ProgrammingError):
            first.execute(text("SELECT * FROM no_such_table"))
        assert first.in_transaction()  # aborted, until rolled back
    assert free(second)


def test_a_connection_that_breaks_gives_it_back_with_its_session(
    connections: tuple[Connection, Connection],
) -> None:
    first, second = connections
    with try_lock(first):
        first.connection.dbapi_connection.close()  # type: ignore[union-attr]
    assert first.invalidated
    # The server gives the lock back once the closed session's backend has exited, a
    # moment later: wait for that on the server, not on a clock.
    with second.begin():
        second.execute(text("SET LOCAL lock_timeout = '10s'"))
        second.execute(text("SELECT pg_advisory_lock(:key)"), {"key": HEAVY_WORK})
    second.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": HEAVY_WORK})
    second.commit()
    assert free(second)


def test_the_key_is_one_bigint(connections: tuple[Connection, Connection]) -> None:
    first, _ = connections
    assert -(2**63) <= HEAVY_WORK < 2**63
    with try_lock(first):
        held = first.execute(
            text(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = "
                "pg_backend_pid() AND ((classid::bigint << 32) | objid::bigint) = :key"
            ),
            {"key": HEAVY_WORK},
        ).scalar_one()
        first.commit()
        assert held == 1
