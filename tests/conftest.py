import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from asgi_lifespan import LifespanManager
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_engine, create_sessionmaker
from app.main import create_app
from app.settings import Settings

TEST_DB = "property_api_test"
UNREACHABLE_PORT = 1


def make_settings(**overrides: Any) -> Settings:
    """Settings from the environment / .env, pointed at the test database unless overridden."""
    return Settings(**{"postgres_db": TEST_DB, **overrides})


async def _admin_execute(settings: Settings, statement: str) -> None:
    """Run one statement (e.g. CREATE DATABASE) on the maintenance database."""
    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        database="postgres",
    )
    try:
        await conn.execute(statement)
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_test_db() -> Iterator[Settings]:
    """A throwaway database created for this session, so tests never see existing data.

    Ingest runs written to a long-lived database would otherwise break "never loaded"
    tests, and those tests delete ingest_runs rows, which must never hit real data.
    """
    base = make_settings()
    name = f"{TEST_DB}_{uuid.uuid4().hex[:8]}"
    settings = make_settings(postgres_db=name)
    asyncio.run(_admin_execute(base, f'CREATE DATABASE "{name}"'))
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("POSTGRES_DB", name)
            command.upgrade(Config("alembic.ini"), "head")
        yield settings
    finally:
        asyncio.run(_admin_execute(base, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


async def _client_for(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings)
    async with (
        LifespanManager(app) as manager,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=manager.app), base_url="http://test"
        ) as client,
    ):
        yield client


@pytest.fixture
async def client(migrated_test_db: Settings) -> AsyncIterator[httpx.AsyncClient]:
    async for c in _client_for(migrated_test_db):
        yield c


@pytest.fixture
async def client_without_db() -> AsyncIterator[httpx.AsyncClient]:
    async for c in _client_for(make_settings(postgres_port=UNREACHABLE_PORT)):
        yield c


@pytest.fixture
async def pluto_loaded(db_session: AsyncSession) -> AsyncIterator[None]:
    """Record a succeeded non-dry-run PLUTO ingest, and remove it afterwards."""
    result = await db_session.execute(
        text(
            "INSERT INTO ingest_runs (dataset, started_at, dry_run, status) "
            "VALUES ('pluto', now(), false, 'succeeded') RETURNING id"
        )
    )
    run_id = result.scalar_one()
    await db_session.commit()
    yield
    await db_session.execute(text("DELETE FROM ingest_runs WHERE id = :id"), {"id": run_id})
    await db_session.commit()


@pytest.fixture
async def db_session(migrated_test_db: Settings) -> AsyncIterator[AsyncSession]:
    engine = create_engine(migrated_test_db)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        yield session
    await engine.dispose()
