import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.db import create_engine, create_sessionmaker
from app.errors import register_error_handlers
from app.logging import configure_logging
from app.routers import corrective_actions as corrective_actions_router
from app.routers import health
from app.routers import property as property_router
from app.routers import search as search_router
from app.routers import violation_records as violation_records_router
from app.settings import Settings, get_settings

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the app. ``http_transport`` replaces the network for every upstream call
    (Socrata, GeoSearch); tests pass a mock so none of them can reach a live service."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.socrata_app_token is None:
            logger.warning("socrata_app_token_missing: Socrata requests will be throttled")
        if settings.agents_api_token is None:
            logger.warning(
                "agents_api_token_missing: /properties/{bbl}/violation-records refuses every "
                "caller; `make env` sets AGENTS_API_TOKEN"
            )
        if settings.internal_api_token is None:
            logger.warning(
                "internal_api_token_missing: the reviewer's corrective-action routes refuse "
                "every caller; `make env` sets INTERNAL_API_TOKEN"
            )
        engine = create_engine(settings)
        app.state.settings = settings
        app.state.sessionmaker = create_sessionmaker(engine)
        async with httpx.AsyncClient(
            timeout=settings.http_timeout_seconds, transport=http_transport
        ) as http_client:
            app.state.http_client = http_client
            try:
                yield
            finally:
                await engine.dispose()

    app = FastAPI(title="Property API", version="0.1.0", lifespan=lifespan)
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(property_router.router)
    app.include_router(search_router.router)
    app.include_router(violation_records_router.router)
    app.include_router(corrective_actions_router.router)
    return app
