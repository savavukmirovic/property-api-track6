"""Module 2 acceptance against live NYC Open Data (`make test-live`). Read-only, no database.

The canary (1493 York Avenue, BBL 1015590019, BIN 1050350) has DOB, ECB and HPD records.
An empty answer here is a suspected bug (padding, column rename, borough spelling), not a
clean building.
"""

import dataclasses
from collections.abc import AsyncIterator

import httpx
import pytest

from app.canary import CANARY_BBL, CANARY_BIN
from app.clients.socrata import SocrataClient
from app.datasets.registry import get_config
from app.fetchers.base import Lot, fetch_rows, lot_where
from app.fetchers.violations import DOB_BIS_FETCHER, ECB_FETCHER, HPD_FETCHER
from app.services.lot_fetch import LotFetcher
from app.settings import Settings

pytestmark = pytest.mark.live


@pytest.fixture
async def socrata() -> AsyncIterator[SocrataClient]:
    async with httpx.AsyncClient(timeout=60) as http:
        yield SocrataClient(http, Settings())


@pytest.mark.parametrize("fetcher", [DOB_BIS_FETCHER, ECB_FETCHER, HPD_FETCHER])
async def test_canary_is_dirty_in_each_source(fetcher: LotFetcher, socrata: SocrataClient) -> None:
    result = await fetcher.fetch(socrata, Lot(CANARY_BBL, (CANARY_BIN,)))
    assert result.rows, f"{fetcher.fetch_key}: no live rows for the canary"
    assert result.source_as_of is not None
    assert result.source_as_of.year >= 2026


@pytest.mark.parametrize("fetcher", [DOB_BIS_FETCHER, ECB_FETCHER])
async def test_swapped_padding_returns_nothing_on_text_columns(
    fetcher: LotFetcher, socrata: SocrataClient
) -> None:
    """DOB BIS and ECB store block/lot as text, so only the right padding matches.

    HPD (and ACRIS) store them as numbers: Socrata casts the literal and either style
    matches, which is why the padding there is pinned in tests/test_registry.py instead.
    """
    config = get_config(fetcher.fetch_key)
    lot_only = Lot(CANARY_BBL)
    assert await fetch_rows(socrata, config.socrata_id, lot_where(config, lot_only))
    swapped = dataclasses.replace(config, padding="unpadded")
    assert await fetch_rows(socrata, config.socrata_id, lot_where(swapped, lot_only)) == []
