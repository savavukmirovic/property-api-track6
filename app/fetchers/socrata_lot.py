"""A per-lot fetcher driven by the registry: lot query → rows → mapped records.

Concrete sources supply only a row mapper and their repository's ``replace``. The
registry gives the Socrata id, padding style and lot columns, so every source builds its
query the same way through ``lot_where``.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.datasets.registry import get_config
from app.fetchers.base import Lot, fetch_rows, lot_where
from app.services.lot_fetch import FetchResult

# (source row, the lot's BBL, fetch time) → bind params, or None to skip the row.
RowMapper = Callable[[dict[str, Any], str, datetime], dict[str, Any] | None]
Replace = Callable[[AsyncSession, str, list[dict[str, Any]]], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class SocrataLotFetcher:
    fetch_key: str
    key_field: str
    map_row: RowMapper
    replace_set: Replace

    async def fetch(self, socrata: SocrataClient, lot: Lot) -> FetchResult:
        config = get_config(self.fetch_key)
        # Captured before the rows, so the payload is never older than its as-of date.
        source_as_of = await socrata.rows_updated_at(config.socrata_id)
        rows = await fetch_rows(socrata, config.socrata_id, lot_where(config, lot))
        fetched_at = datetime.now(tz=UTC)
        by_key: dict[str, dict[str, Any]] = {}
        for row in rows:
            mapped = self.map_row(row, lot.bbl, fetched_at)
            if mapped is not None:
                by_key[mapped[self.key_field]] = mapped
        return FetchResult(rows=list(by_key.values()), source_as_of=source_as_of)

    async def replace(self, session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
        await self.replace_set(session, bbl, rows)
