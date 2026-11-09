from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_engine, create_sessionmaker
from app.settings import Settings


@pytest.fixture
async def db_session(migrated_test_db: Settings) -> AsyncIterator[AsyncSession]:
    engine = create_engine(migrated_test_db)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        yield session
    await engine.dispose()


async def test_core_tables_exist(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN (
                'pluto', 'building_footprints', 'acris_codes', 'acris_legals',
                'acris_master', 'acris_parties', 'dob_violations', 'ecb_violations',
                'hpd_violations', 'dob_permits', 'bbl_fetches', 'dataset_freshness',
                'ingest_runs'
              )
            ORDER BY table_name
            """
        )
    )
    names = [row[0] for row in result]
    assert len(names) == 13
