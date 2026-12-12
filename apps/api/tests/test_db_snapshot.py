"""app.db.begin_snapshot: one read-only REPEATABLE READ transaction, undone by the pool."""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import begin_snapshot, create_engine, create_sessionmaker
from app.repositories.fetches import FetchRepository
from app.schemas.property import Dataset, SourceStatus
from app.settings import Settings

SNAPSHOT_BBL = "1000020002"
COUNT = text("SELECT count(*) FROM bbl_fetches WHERE bbl = :bbl")


async def _setting(session: AsyncSession, name: str) -> str:
    value: str = (await session.execute(text(f"SHOW {name}"))).scalar_one()
    return value


async def test_a_snapshot_is_repeatable_read_and_read_only(db_session: AsyncSession) -> None:
    await begin_snapshot(db_session)

    assert await _setting(db_session, "transaction_isolation") == "repeatable read"
    assert await _setting(db_session, "transaction_read_only") == "on"
    await db_session.rollback()


async def test_a_snapshot_does_not_see_a_later_commit(migrated_test_db: Settings) -> None:
    engine = create_engine(migrated_test_db)
    sessions = create_sessionmaker(engine)
    try:
        async with sessions() as reader, sessions() as writer:
            await begin_snapshot(reader)
            first = (await reader.execute(COUNT, {"bbl": SNAPSHOT_BBL})).scalar_one()

            await FetchRepository(writer).record_success(
                SNAPSHOT_BBL,
                Dataset.HPD_VIOLATIONS.value,
                status=SourceStatus.OK,
                source_as_of=None,
                row_count=0,
                at=datetime.now(UTC),
            )
            await writer.commit()

            again = (await reader.execute(COUNT, {"bbl": SNAPSHOT_BBL})).scalar_one()
            await reader.rollback()
            after = (await reader.execute(COUNT, {"bbl": SNAPSHOT_BBL})).scalar_one()

            assert (first, again, after) == (0, 0, 1)
    finally:
        async with sessions() as cleanup:
            await cleanup.execute(
                text("DELETE FROM bbl_fetches WHERE bbl = :bbl"), {"bbl": SNAPSHOT_BBL}
            )
            await cleanup.commit()
        await engine.dispose()


async def test_the_next_transaction_on_the_connection_is_ordinary_again(
    migrated_test_db: Settings,
) -> None:
    # One pooled connection, so the second session gets the snapshot's connection back.
    engine = create_async_engine(migrated_test_db.database_url, pool_size=1, max_overflow=0)
    sessions = create_sessionmaker(engine)
    try:
        async with sessions() as snapshot:
            await begin_snapshot(snapshot)
            pid = (await snapshot.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        async with sessions() as ordinary:
            assert (await ordinary.execute(text("SELECT pg_backend_pid()"))).scalar_one() == pid
            assert await _setting(ordinary, "transaction_isolation") == "read committed"
            assert await _setting(ordinary, "transaction_read_only") == "off"
    finally:
        await engine.dispose()
