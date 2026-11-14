import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.repositories.health import HealthRepository
from app.schemas.errors import ErrorCode
from app.schemas.health import ReadyResponse

logger = logging.getLogger(__name__)


async def check_readiness(session: AsyncSession, timeout_seconds: float) -> ReadyResponse:
    repo = HealthRepository(session)
    try:
        async with asyncio.timeout(timeout_seconds):
            await repo.ping()
            version = await repo.postgis_version()
    except (TimeoutError, OSError, SQLAlchemyError) as exc:
        logger.warning("readiness_check_failed", extra={"error": type(exc).__name__})
        raise AppError(ErrorCode.DB_UNAVAILABLE, "Database is not reachable or not ready") from exc
    return ReadyResponse(postgis_version=version)
