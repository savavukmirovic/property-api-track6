from typing import Any

import httpx

from app.errors import AppError
from app.schemas.errors import ErrorCode
from app.settings import Settings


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
