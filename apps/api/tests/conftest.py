import asyncio
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from asgi_lifespan import LifespanManager
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import clear_metadata_cache
from app.db import create_engine, create_sessionmaker
from app.main import create_app
from app.schemas.property import Dataset
from app.settings import Settings
from pipelines.ingest_acris_codes import acris_code_row_from_socrata
from pipelines.ingest_footprints import footprint_row_from_socrata
from pipelines.ingest_pluto import pluto_row_from_socrata
from tests.factories.bulk import footprint_socrata_row
from tests.factories.canary_socrata import canary_rows
from tests.factories.pluto import pluto_socrata_row
from tests.factories.upstream import upstream_transport

TEST_DB = "property_api_test"
UNREACHABLE_PORT = 1

# The bulk as-of dates the ``canary_loaded`` fixture records, one per dataset and all
# different so a mix-up between datasets shows.
CANARY_BULK_AS_OF = {
    Dataset.PLUTO.value: datetime(2026, 8, 1, tzinfo=UTC),
    Dataset.BUILDING_FOOTPRINTS.value: datetime(2026, 9, 2, tzinfo=UTC),
    Dataset.ACRIS_CODES.value: datetime(2026, 10, 3, tzinfo=UTC),
}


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


@asynccontextmanager
async def _client_for(
    settings: Settings, transport: httpx.AsyncBaseTransport
) -> AsyncIterator[httpx.AsyncClient]:
    """The app under test, with ``transport`` standing in for every upstream service."""
    clear_metadata_cache()
    app = create_app(settings, http_transport=transport)
    try:
        async with (
            LifespanManager(app) as manager,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=manager.app), base_url="http://test"
            ) as client,
        ):
            yield client
    finally:
        clear_metadata_cache()


@pytest.fixture
def http_transport() -> httpx.AsyncBaseTransport:
    """The upstream the ``client`` fixture talks to: recorded GeoSearch and Socrata only.

    Override this fixture in a test module to change the transport's options.
    """
    return upstream_transport()


@pytest.fixture
def upstream_client(
    migrated_test_db: Settings,
) -> Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]:
    """``async with upstream_client(upstream_transport(fail=...)) as client:`` for one test.

    Keyword arguments override fields of the test settings, e.g. ``agents_api_token``.
    """

    def make(
        transport: httpx.AsyncBaseTransport, **overrides: Any
    ) -> AbstractAsyncContextManager[httpx.AsyncClient]:
        return _client_for(migrated_test_db.model_copy(update=overrides), transport)

    return make


@pytest.fixture
async def client(
    migrated_test_db: Settings, http_transport: httpx.AsyncBaseTransport
) -> AsyncIterator[httpx.AsyncClient]:
    async with _client_for(migrated_test_db, http_transport) as c:
        yield c


@pytest.fixture
async def client_without_db(
    http_transport: httpx.AsyncBaseTransport,
) -> AsyncIterator[httpx.AsyncClient]:
    async with _client_for(make_settings(postgres_port=UNREACHABLE_PORT), http_transport) as c:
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


_PLUTO_COLUMNS = (
    "bbl, address, zonedist1, overlay1, builtfar, residfar, commfar, facilfar, "
    "ownername, condono, version, geom, raw, ingested_at"
)
_INSERT_PLUTO = text(
    f"""
    INSERT INTO pluto ({_PLUTO_COLUMNS})
    VALUES (
        :bbl, :address, :zonedist1, :overlay1, :builtfar, :residfar, :commfar, :facilfar,
        :ownername, :condono, :version,
        CASE WHEN :has_geom THEN ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) ELSE NULL END,
        CAST(:raw AS jsonb), :ingested_at
    )
    """  # noqa: S608 - column list is a module constant, values are bound
)
_INSERT_FOOTPRINT = text(
    """
    INSERT INTO building_footprints
        (footprint_id, bin, base_bbl, mappluto_bbl, raw, ingested_at)
    VALUES
        (:footprint_id, :bin, :base_bbl, :mappluto_bbl, CAST(:raw AS jsonb), :ingested_at)
    """
)
_INSERT_ACRIS_CODE = text(
    """
    INSERT INTO acris_codes (doc_type, doc_type_description, class_code_description,
                             party1_type, party2_type, party3_type, ingested_at)
    VALUES (:doc_type, :doc_type_description, :class_code_description,
            :party1_type, :party2_type, :party3_type, :ingested_at)
    """
)
# What a profile request writes for a lot. The test database is created for this session,
# so the tables are emptied whole.
_PER_LOT_TABLES = (
    "acris_parties",
    "acris_master",
    "acris_legals",
    "dob_violations",
    "ecb_violations",
    "hpd_violations",
    "dob_permits",
    "bbl_fetches",
)


@pytest.fixture
async def canary_loaded(db_session: AsyncSession) -> AsyncIterator[None]:
    """The three bulk loads as a full ingest leaves them, for the canary building only.

    Records a succeeded non-dry-run ``ingest_runs`` row with a ``source_as_of``
    (``CANARY_BULK_AS_OF``) for ``pluto``, ``building_footprints`` and ``acris_codes``, and
    loads the canary PLUTO row, the canary footprint and every ACRIS control code from the
    recorded Socrata rows. Everything is removed afterwards, including what a profile
    request wrote for the lot.
    """
    now = datetime.now(tz=UTC)
    pluto, _ = pluto_row_from_socrata(pluto_socrata_row(), ingested_at=now)
    footprint = footprint_row_from_socrata(footprint_socrata_row(), now)
    codes = [acris_code_row_from_socrata(r, now) for r in canary_rows("7isb-wh4c")]
    assert pluto is not None
    assert footprint is not None

    await db_session.execute(text("DELETE FROM pluto WHERE bbl = :bbl"), {"bbl": pluto["bbl"]})
    await db_session.execute(
        text("DELETE FROM building_footprints WHERE footprint_id = :id"),
        {"id": footprint["footprint_id"]},
    )
    await db_session.execute(text("DELETE FROM acris_codes"))
    await db_session.execute(_INSERT_PLUTO, pluto)
    await db_session.execute(_INSERT_FOOTPRINT, footprint)
    await db_session.execute(_INSERT_ACRIS_CODE, [c for c in codes if c is not None])
    run_ids: list[int] = []
    for dataset, source_as_of in CANARY_BULK_AS_OF.items():
        result = await db_session.execute(
            text(
                "INSERT INTO ingest_runs (dataset, started_at, finished_at, dry_run, status, "
                "source_as_of) VALUES (:dataset, :now, :now, false, 'succeeded', :source_as_of) "
                "RETURNING id"
            ),
            {"dataset": dataset, "now": now, "source_as_of": source_as_of},
        )
        run_ids.append(result.scalar_one())
    await db_session.commit()
    try:
        yield
    finally:
        await db_session.rollback()
        for table in _PER_LOT_TABLES:
            await db_session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - constants
        await db_session.execute(text("DELETE FROM acris_codes"))
        await db_session.execute(
            text("DELETE FROM building_footprints WHERE footprint_id = :id"),
            {"id": footprint["footprint_id"]},
        )
        await db_session.execute(text("DELETE FROM pluto WHERE bbl = :bbl"), {"bbl": pluto["bbl"]})
        await db_session.execute(
            text("DELETE FROM ingest_runs WHERE id = ANY(CAST(:ids AS bigint[]))"),
            {"ids": run_ids},
        )
        await db_session.commit()


@pytest.fixture
async def db_session(migrated_test_db: Settings) -> AsyncIterator[AsyncSession]:
    engine = create_engine(migrated_test_db)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        yield session
    await engine.dispose()
