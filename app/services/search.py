from app.clients.geosearch import GeoSearchClient
from app.schemas.search import SearchResponse


async def search_addresses(client: GeoSearchClient, q: str, limit: int) -> SearchResponse:
    results = await client.search(q, limit)
    return SearchResponse(results=results[:limit])
