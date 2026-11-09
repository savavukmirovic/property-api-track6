from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from asgi_lifespan import LifespanManager
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_engine, create_sessionmaker
from app.main import create_app
from app.settings import Settings

TEST_DB = "property_api_test"
UNREACHABLE_PORT = 1


def make_settings(**overrides: Any) -> Settings:
    """Settings from the environment / .env, pointed at the test database unless overridden."""
    return Settings(**{"postgres_db": TEST_DB, **overrides})


@pytest.fixture(scope="session")
def migrated_test_db() -> Iterator[Settings]:
    settings = make_settings()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_DB", settings.postgres_db)
        command.upgrade(Config("alembic.ini"), "head")
    yield settings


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
async def db_session(migrated_test_db: Settings) -> AsyncIterator[AsyncSession]:
    engine = create_engine(migrated_test_db)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        yield session
    await engine.dispose()
