"""The --bbl slices of the bulk jobs and the demo seed (compose's demo-seed service)."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL
from app.schemas.property import Dataset
from app.settings import Settings
from pipelines import demo_seed, ingest_acris_codes, ingest_footprints, ingest_pluto
from pipelines.demo_seed import DEFAULT_BBLS, demo_bbls, find_missing, seed
from pipelines.ingest_common import bbl_in, parse_bbls, run_bulk_ingest
from tests.factories.bulk import footprint_socrata_row
from tests.factories.canary_socrata import canary_rows, canary_socrata_transport
from tests.factories.pluto import pluto_socrata_row
from tests.factories.upstream import offline_transport

OTHER_BBL = "1015590001"  # a neighbour of the canary that the seed does not load
ROWS_UPDATED_AT = 1_794_130_746
# What a seed writes for a lot; the test database is this session's own.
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

UpstreamClient = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def seed_log(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> pytest.LogCaptureFixture:
    """The seed's log. Alembic's fileConfig (the test database's migration) disables the
    loggers that exist when it runs, the seed's among them: switch it back on."""
    monkeypatch.setattr(logging.getLogger(demo_seed.__name__), "disabled", False)
    caplog.set_level(logging.INFO, logger=demo_seed.__name__)
    return caplog


def _bulk_rows(dataset: str, where: str | None) -> list[dict[str, Any]]:
    """The recorded bulk rows a slice of the canary lot gets; any other slice gets none."""
    if dataset == ingest_acris_codes.SOCRATA_DATASET_ID:
        assert where is None, "ACRIS codes are always loaded whole"
        return canary_rows(dataset)
    assert where is not None, f"{dataset} must be loaded as a slice"
    if CANARY_BBL not in where:
        return []
    if dataset == ingest_pluto.SOCRATA_DATASET_ID:
        return [pluto_socrata_row()]
    return [footprint_socrata_row()]


def seed_transport(calls: list[str] | None = None) -> httpx.MockTransport:
    """The canary's per-lot datasets, plus the three bulk datasets a seed asks for."""
    per_lot = canary_socrata_transport(calls=calls)
    bulk = {
        ingest_pluto.SOCRATA_DATASET_ID,
        ingest_footprints.SOCRATA_DATASET_ID,
        ingest_acris_codes.SOCRATA_DATASET_ID,
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        dataset = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        if dataset in bulk:
            if calls is not None:
                calls.append(dataset)
            if request.url.path.startswith("/api/views/"):
                return httpx.Response(200, json={"rowsUpdatedAt": ROWS_UPDATED_AT})
            params = dict(request.url.params)
            assert params["$order"] == ":id"
            rows = _bulk_rows(dataset, params.get("$where"))
            offset, limit = int(params["$offset"]), int(params["$limit"])
            return httpx.Response(200, json=rows[offset : offset + limit])
        return await per_lot.handle_async_request(request)

    return httpx.MockTransport(handler)


@pytest.fixture
async def empty_lots(db_session: AsyncSession) -> AsyncIterator[None]:
    """No Track 1 data for the canary lot, no ACRIS codes; the same again afterwards."""
    before_id = int(
        (
            await db_session.execute(text("SELECT COALESCE(MAX(id), 0) FROM ingest_runs"))
        ).scalar_one()
    )

    async def wipe() -> None:
        await db_session.rollback()
        for table in _PER_LOT_TABLES:
            await db_session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - constants
        await db_session.execute(text("DELETE FROM acris_codes"))
        await db_session.execute(
            text("DELETE FROM building_footprints WHERE base_bbl = :bbl OR mappluto_bbl = :bbl"),
            {"bbl": CANARY_BBL},
        )
        await db_session.execute(text("DELETE FROM pluto WHERE bbl = :bbl"), {"bbl": CANARY_BBL})
        await db_session.execute(text("DELETE FROM ingest_runs WHERE id > :id"), {"id": before_id})
        await db_session.commit()

    await wipe()
    try:
        yield
    finally:
        await wipe()


async def _runs(session: AsyncSession) -> dict[str, tuple[Any, Any]]:
    """Each dataset's latest succeeded run: (source_as_of, source_version)."""
    result = await session.execute(
        text(
            """
            SELECT DISTINCT ON (dataset) dataset, source_as_of, source_version
            FROM ingest_runs WHERE status = 'succeeded' AND dry_run = false
            ORDER BY dataset, id DESC
            """
        )
    )
    return {str(row.dataset): (row.source_as_of, row.source_version) for row in result}


# --- the slices -----------------------------------------------------------------------


def test_bbl_in_interpolates_only_ten_digit_lots() -> None:
    assert bbl_in("bbl", ["1008370012", "1015590019"], numeric=True) == (
        "bbl in (1008370012, 1015590019)"
    )
    assert bbl_in("base_bbl", ["1008370012"], numeric=False) == "base_bbl in ('1008370012')"
    for bad in (["1008370012') OR ('1"], ["123"], []):
        with pytest.raises(ValueError, match=r"BBL"):
            bbl_in("bbl", bad, numeric=True)


def test_parse_bbls_normalises_and_keeps_each_once() -> None:
    assert parse_bbls(["1015590019.00000000", " 1008370012", "1015590019"]) == (
        CANARY_BBL,
        "1008370012",
    )
    with pytest.raises(ValueError, match="bbl"):
        parse_bbls(["6008370012"])


def test_slices_ask_for_the_lots_in_each_sources_column_type() -> None:
    assert ingest_pluto.slice_where([CANARY_BBL]) == f"bbl in ({CANARY_BBL})"
    assert ingest_footprints.slice_where([CANARY_BBL]) == (
        f"base_bbl in ('{CANARY_BBL}') OR mappluto_bbl in ('{CANARY_BBL}')"
    )


async def test_a_dataset_without_a_bbl_cannot_be_sliced(migrated_test_db: Settings) -> None:
    with pytest.raises(ValueError, match="cannot be sliced"):
        await run_bulk_ingest(
            ingest_acris_codes.SPEC,
            dry_run=False,
            limit=None,
            settings=migrated_test_db,
            bbls=[CANARY_BBL],
        )


def test_only_sliceable_jobs_take_bbl(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        ingest_acris_codes.main(["--bbl", CANARY_BBL])
    assert exit_info.value.code == 2
    assert "unrecognized arguments: --bbl" in capsys.readouterr().err
    for job in (ingest_footprints.main, ingest_pluto.main):
        with pytest.raises(SystemExit) as exit_info:
            job(["--bbl", "123"])
        assert exit_info.value.code == 2
        assert "--bbl" in capsys.readouterr().err


@pytest.mark.usefixtures("empty_lots")
async def test_footprint_slice_loads_the_lot_without_claiming_the_source_date(
    db_session: AsyncSession, migrated_test_db: Settings
) -> None:
    calls: list[str] = []
    async with httpx.AsyncClient(transport=seed_transport(calls)) as http:
        code = await run_bulk_ingest(
            ingest_footprints.SPEC,
            dry_run=False,
            limit=None,
            http=http,
            settings=migrated_test_db,
            bbls=[CANARY_BBL],
        )
    assert code == 0
    count = await db_session.scalar(
        text("SELECT count(*) FROM building_footprints WHERE base_bbl = :bbl"), {"bbl": CANARY_BBL}
    )
    assert count == 1
    assert (await _runs(db_session))[Dataset.BUILDING_FOOTPRINTS.value] == (None, None)


@pytest.mark.usefixtures("empty_lots")
async def test_pluto_slice_records_neither_source_date_nor_release(
    db_session: AsyncSession, migrated_test_db: Settings
) -> None:
    async with httpx.AsyncClient(transport=seed_transport()) as http:
        code = await ingest_pluto.run_ingest(
            dry_run=False, limit=None, http=http, settings=migrated_test_db, bbls=[CANARY_BBL]
        )
    assert code == 0
    assert await db_session.scalar(
        text("SELECT count(*) FROM pluto WHERE bbl = :bbl"), {"bbl": CANARY_BBL}
    )
    assert (await _runs(db_session))[Dataset.PLUTO.value] == (None, None)


# --- the seed ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_BBLS),
        ("  ", DEFAULT_BBLS),
        ("1008370012", ("1008370012",)),
        ("1008370012, 1015590019 1008370012", ("1008370012", CANARY_BBL)),
    ],
)
def test_demo_bbls_from_the_environment(raw: str | None, expected: tuple[str, ...]) -> None:
    assert demo_bbls(raw) == expected


@pytest.mark.usefixtures("empty_lots")
async def test_seed_loads_an_empty_database_then_never_calls_the_network_again(
    db_session: AsyncSession, migrated_test_db: Settings, upstream_client: UpstreamClient
) -> None:
    assert not (await find_missing(migrated_test_db, [CANARY_BBL])).nothing
    calls: list[str] = []
    async with httpx.AsyncClient(transport=seed_transport(calls)) as http:
        assert await seed([CANARY_BBL], settings=migrated_test_db, http=http)
    assert calls, "the first seed fetches"

    runs = await _runs(db_session)
    assert runs[Dataset.ACRIS_CODES.value][0] is not None  # loaded whole: dated
    assert runs[Dataset.PLUTO.value] == (None, None)  # a slice: not dated
    assert runs[Dataset.BUILDING_FOOTPRINTS.value] == (None, None)

    offline: list[str] = []
    async with httpx.AsyncClient(transport=offline_transport(offline)) as http:
        assert await seed([CANARY_BBL], settings=migrated_test_db, http=http)
    assert offline == []

    async with upstream_client(offline_transport(offline)) as client:
        profile = await client.get(f"/properties/{CANARY_BBL}")
        other = await client.get(f"/properties/{OTHER_BBL}")
    assert profile.status_code == 200, profile.text
    assert other.status_code == 404
    assert offline == []


@pytest.mark.usefixtures("empty_lots")
async def test_seed_without_network_writes_nothing_and_says_why(
    db_session: AsyncSession, migrated_test_db: Settings, seed_log: pytest.LogCaptureFixture
) -> None:
    calls: list[str] = []
    async with httpx.AsyncClient(transport=offline_transport(calls)) as http:
        assert not await seed([CANARY_BBL], settings=migrated_test_db, http=http)
    assert len(calls) == 1, "one probe, no retries"
    assert "not reachable (ConnectError)" in seed_log.text
    assert await _runs(db_session) == {}


@pytest.mark.usefixtures("empty_lots")
async def test_seed_stops_at_its_time_budget(
    migrated_test_db: Settings, seed_log: pytest.LogCaptureFixture
) -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/views/"):
            return httpx.Response(200, json={"rowsUpdatedAt": ROWS_UPDATED_AT})
        await asyncio.sleep(5)
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as http:
        complete = await seed(
            [CANARY_BBL], settings=migrated_test_db, http=http, budget_seconds=0.3
        )
    assert not complete
    assert "stopped after 0 s" in seed_log.text


def test_main_exits_zero_unless_strict(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, ...]] = []

    async def incomplete(bbls: tuple[str, ...], **_: Any) -> bool:
        seen.append(bbls)
        return False

    monkeypatch.setattr(demo_seed, "seed", incomplete)
    monkeypatch.setenv("DEMO_BBLS", "1008370012")
    for argv, code in (([], 0), (["--strict"], 1), (["--bbl", CANARY_BBL], 0)):
        with pytest.raises(SystemExit) as exit_info:
            demo_seed.main(argv)
        assert exit_info.value.code == code
    assert seen == [("1008370012",), ("1008370012",), (CANARY_BBL,)]
    for argv in (["--bbl", "abc"], ["--timeout", "0"]):
        with pytest.raises(SystemExit) as exit_info:
            demo_seed.main(argv)
        assert exit_info.value.code == 2
