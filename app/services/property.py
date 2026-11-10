from app.errors import AppError
from app.repositories.property import PropertyRepository
from app.schemas.errors import ErrorCode
from app.schemas.property import PropertyProfile


async def get_property_profile(repo: PropertyRepository, bbl: str) -> PropertyProfile:
    # An empty table makes every BBL look absent; say "not loaded" rather than "not found".
    if not await repo.pluto_loaded():
        raise AppError(
            ErrorCode.DATA_NOT_LOADED,
            "PLUTO has not been loaded. Run `make ingest-pluto` to load it.",
        )
    profile = await repo.get_profile(bbl)
    if profile is None:
        raise AppError(ErrorCode.NOT_FOUND, f"No property found for BBL {bbl}")
    return profile
