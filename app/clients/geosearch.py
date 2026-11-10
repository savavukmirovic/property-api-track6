import re

import httpx

from app.canary import CANARY_BBL, CANARY_BIN, CANARY_LABEL
from app.schemas.search import SearchResult
from app.settings import Settings

_ABBREVIATIONS = {"av": "avenue", "ave": "avenue"}
# A query must name the building (house number and street), not just share a word with it.
_CANARY_REQUIRED_TOKENS = frozenset({"1493", "york"})


def _tokens(text: str) -> set[str]:
    return {_ABBREVIATIONS.get(t, t) for t in re.findall(r"[a-z0-9]+", text.lower())}


def _canary_result() -> SearchResult:
    return SearchResult(bbl=CANARY_BBL, bin=CANARY_BIN, label=CANARY_LABEL, confidence=1.0)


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
        if not query_tokens >= _CANARY_REQUIRED_TOKENS or not query_tokens <= _tokens(CANARY_LABEL):
            return []
        return [_canary_result()][:limit]
