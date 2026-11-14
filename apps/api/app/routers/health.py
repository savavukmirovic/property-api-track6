from fastapi import APIRouter

from app.deps import SessionDep, SettingsDep
from app.schemas.errors import ErrorResponse
from app.schemas.health import HealthResponse, ReadyResponse
from app.services.health import check_readiness

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health() -> HealthResponse:
    return HealthResponse()


@router.get(
    "/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ErrorResponse, "description": "Database unavailable"}},
    summary="Readiness probe: database and PostGIS reachable",
)
async def ready(session: SessionDep, settings: SettingsDep) -> ReadyResponse:
    return await check_readiness(session, settings.db_ready_timeout_seconds)
