from app.errors import AppError
from app.repositories.property import PropertyRepository
from app.schemas.errors import ErrorCode
from app.schemas.property import PropertyProfile


async def get_property_profile(repo: PropertyRepository, bbl: str) -> PropertyProfile:
    profile = await repo.get_profile(bbl)
    if profile is None:
        raise AppError(ErrorCode.NOT_FOUND, f"No property found for BBL {bbl}")
    return profile
