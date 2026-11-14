from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import GeoSearchDep
from app.schemas.errors import ErrorResponse
from app.schemas.search import SearchQuery, SearchResponse
from app.services.search import search_addresses

router = APIRouter(tags=["search"])


@router.get(
    "/search",
    response_model=SearchResponse,
    responses={
        422: {"model": ErrorResponse, "description": "Invalid q or limit"},
        502: {"model": ErrorResponse, "description": "Geocoder unavailable"},
    },
    summary="Resolve an address to BBL and BIN",
)
async def search(
    geosearch: GeoSearchDep,
    q: Annotated[SearchQuery, Query(description="Address text, 3 to 200 characters")],
    limit: Annotated[int, Query(ge=1, le=10, description="Maximum results")] = 5,
) -> SearchResponse:
    return await search_addresses(geosearch, q, limit)
