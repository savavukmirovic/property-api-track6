import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.errors import AppError
from app.schemas.errors import ErrorCode
from app.settings import Settings

# Epoch values above this are milliseconds (10**11 s is the year 5138).
_EPOCH_MS_THRESHOLD = 10**11
# How long a captured rowsUpdatedAt is reused before asking Socrata again.
METADATA_CACHE_SECONDS = 600.0

# (base_url, view_id) -> (monotonic capture time, rowsUpdatedAt). Process-wide on purpose:
# a SocrataClient is built per request, and one request fans out to ~10 datasets.
_rows_updated_at_cache: dict[tuple[str, str], tuple[float, datetime | None]] = {}
_column_max_cache: dict[tuple[str, str], tuple[float, str | None]] = {}


def parse_rows_updated_at(metadata: dict[str, Any]) -> datetime | None:
    """Socrata view metadata ``rowsUpdatedAt`` → timezone-aware UTC.

    Socrata sends epoch **seconds** (``/api/views/5zhs-2jue.json`` had 1794130746, i.e.
    2026-11-08). Reading it as milliseconds gave 1970-01-21. Millisecond values are still
    accepted so a source that switches unit cannot silently do that again.
    """
    raw = metadata.get("rowsUpdatedAt")
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        epoch = int(raw)
    elif isinstance(raw, str) and raw.strip().isdigit():
        epoch = int(raw.strip())
    else:
        return None
    if epoch <= 0:
        return None
    seconds = epoch / 1000.0 if epoch > _EPOCH_MS_THRESHOLD else float(epoch)
    return datetime.fromtimestamp(seconds, tz=UTC)


def clear_metadata_cache() -> None:
    _rows_updated_at_cache.clear()
    _column_max_cache.clear()


class SocrataClient:
    """NYC Open Data (Socrata SODA) client on the app's shared AsyncClient."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._base_url = str(settings.socrata_base_url).rstrip("/")
        self._token = settings.socrata_app_token

    def _headers(self) -> dict[str, str]:
        if self._token is None:
            return {}
        return {"X-App-Token": self._token.get_secret_value()}

    async def get_rows(self, dataset_id: str, params: dict[str, str]) -> list[dict[str, Any]]:
        try:
            response = await self._http.get(
                f"{self._base_url}/resource/{dataset_id}.json",
                params=params,
                headers=self._headers(),
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "NYC Open Data is not reachable or not ready",
            ) from exc
        rows: list[dict[str, Any]] = response.json()
        return rows

    async def get_view_metadata(self, view_id: str) -> dict[str, Any]:
        try:
            response = await self._http.get(
                f"{self._base_url}/api/views/{view_id}.json",
                headers=self._headers(),
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "NYC Open Data metadata is not reachable",
            ) from exc
        body: dict[str, Any] = response.json()
        return body

    async def rows_updated_at(self, view_id: str) -> datetime | None:
        """The dataset's ``rowsUpdatedAt``, captured now or within the last 10 minutes."""
        key = (self._base_url, view_id)
        cached = _rows_updated_at_cache.get(key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < METADATA_CACHE_SECONDS:
            return cached[1]
        value = parse_rows_updated_at(await self.get_view_metadata(view_id))
        _rows_updated_at_cache[key] = (now, value)
        return value

    async def column_max(self, view_id: str, column: str) -> str | None:
        """``max(column)`` over the whole dataset, as Socrata returns it (cached 10 minutes).

        ``column`` must be a plain identifier; it is interpolated into ``$select``.
        """
        if not column.isidentifier():
            msg = f"not a column name: {column!r}"
            raise ValueError(msg)
        key = (self._base_url, f"{view_id}:max({column})")
        cached = _column_max_cache.get(key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < METADATA_CACHE_SECONDS:
            return cached[1]
        rows = await self.get_rows(view_id, {"$select": f"max({column}) AS value"})
        raw = rows[0].get("value") if rows else None
        value = raw if isinstance(raw, str) else None
        _column_max_cache[key] = (now, value)
        return value
