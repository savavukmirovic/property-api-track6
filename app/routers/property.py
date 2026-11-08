from typing import Annotated

from fastapi import APIRouter, Path

from app.repositories.property import PropertyRepository
from app.schemas.errors import ErrorResponse
from app.schemas.property import Bbl, PropertyProfile
from app.services.property import get_property_profile

router = APIRouter(tags=["properties"])


@router.get(
    "/properties/{bbl}",
    response_model=PropertyProfile,
    responses={
        404: {"model": ErrorResponse, "description": "No property for this BBL"},
        422: {"model": ErrorResponse, "description": "Malformed BBL"},
    },
    summary="Property profile for a tax lot",
)
async def read_property(
    bbl: Annotated[Bbl, Path(description="10-digit BBL, e.g. 1015590019")],
) -> PropertyProfile:
    return await get_property_profile(PropertyRepository(), bbl)
