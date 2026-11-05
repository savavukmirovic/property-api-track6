import httpx

from app.settings import Settings


class GeoSearchClient:
    """NYC GeoSearch v2 client on the app's shared AsyncClient. Endpoints arrive in Step 7."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._base_url = str(settings.geosearch_base_url).rstrip("/")

    @property
    def base_url(self) -> str:
        return self._base_url
