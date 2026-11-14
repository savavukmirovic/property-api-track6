from typing import Any

import httpx

from app.errors import AppError
from app.identity import normalise_bbl_string, normalise_bin
from app.schemas.errors import ErrorCode
from app.schemas.search import SearchResult
from app.settings import Settings


def _pad(feature: Any) -> dict[str, Any]:
    """``properties.addendum.pad`` of a feature, or ``{}`` when any level is missing."""
    node: Any = feature
    for key in ("properties", "addendum", "pad"):
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


def _confidence(properties: Any) -> float | None:
    raw = properties.get("confidence") if isinstance(properties, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 <= raw <= 1:
        return None
    return float(raw)


def _label(properties: Any) -> str | None:
    if not isinstance(properties, dict):
        return None
    for key in ("label", "name"):
        value = properties.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _result_from_feature(feature: Any) -> SearchResult | None:
    """One GeoSearch feature as a result, or None when it cannot be used.

    A feature is unusable without a valid BBL, a confidence between 0 and 1, or a label.
    A missing or placeholder BIN is fine: the result carries ``bin = None``.
    """
    if not isinstance(feature, dict):
        return None
    pad = _pad(feature)
    raw_bbl = pad.get("bbl")
    if not isinstance(raw_bbl, str):
        return None
    try:
        bbl = normalise_bbl_string(raw_bbl)
    except ValueError:
        return None
    properties = feature.get("properties")
    confidence = _confidence(properties)
    label = _label(properties)
    if confidence is None or label is None:
        return None
    return SearchResult(
        bbl=bbl, bin=normalise_bin(pad.get("bin")), label=label, confidence=confidence
    )


class GeoSearchClient:
    """NYC GeoSearch v2 client on the app's shared AsyncClient."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._base_url = str(settings.geosearch_base_url).rstrip("/")

    @property
    def base_url(self) -> str:
        return self._base_url

    async def search(self, q: str, limit: int) -> list[SearchResult]:
        """Address search, best match first, at most ``limit`` results.

        Repeats of the same (bbl, bin) are dropped, keeping the first. Raises
        ``AppError(UPSTREAM_UNAVAILABLE)`` when GeoSearch cannot be reached, answers with
        an error status, or sends a body that is not a GeoSearch feature collection.
        """
        try:
            response = await self._http.get(
                f"{self._base_url}/v2/search", params={"text": q, "size": str(limit)}
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError(
                ErrorCode.UPSTREAM_UNAVAILABLE, "NYC GeoSearch is not reachable or not ready"
            ) from exc
        features = body.get("features") if isinstance(body, dict) else None
        if not isinstance(features, list):
            raise AppError(
                ErrorCode.UPSTREAM_UNAVAILABLE, "NYC GeoSearch returned an unexpected response"
            )
        results: list[SearchResult] = []
        seen: set[tuple[str, str | None]] = set()
        for feature in features:
            result = _result_from_feature(feature)
            if result is None or (result.bbl, result.bin) in seen:
                continue
            seen.add((result.bbl, result.bin))
            results.append(result)
        return results[:limit]
