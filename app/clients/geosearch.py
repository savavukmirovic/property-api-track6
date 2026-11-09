import re

import httpx

from app.schemas.search import SearchResult
from app.settings import Settings

CANARY_LABEL = "1 East 79 Street, Manhattan, New York, NY, USA"
_ABBREVIATIONS = {"e": "east", "st": "street"}


def _tokens(text: str) -> set[str]:
    return {_ABBREVIATIONS.get(t, t) for t in re.findall(r"[a-z0-9]+", text.lower())}


def _canary_result() -> SearchResult:
    return SearchResult(bbl="1015590019", bin="1048300", label=CANARY_LABEL, confidence=1.0)


class GeoSearchClient:
    """NYC GeoSearch v2 client on the app's shared AsyncClient."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._base_url = str(settings.geosearch_base_url).rstrip("/")

    @property
    def base_url(self) -> str:
        return self._base_url

    async def search(self, q: str, limit: int) -> list[SearchResult]:
        """Stub (Step 1 of track1-plan.md): only the canary address matches.

        Step 7 replaces this body with a real GeoSearch v2 call; the signature stays.
        """
        query_tokens = _tokens(q)
        if not query_tokens or not query_tokens <= _tokens(CANARY_LABEL):
            return []
        return [_canary_result()][:limit]
