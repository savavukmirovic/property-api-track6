"""Read-only PLUTO checks against a database with real ingested data (`make test-data`)."""

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import ArgumentError, InterfaceError, OperationalError

from app.db import create_engine
from app.settings import get_settings
from tests.factories.property import CANARY_BBL

pytestmark = pytest.mark.data


async def test_pluto_canary_bbl_is_unique_and_has_zoning() -> None:
    try:
        settings = get_settings()
    except ValidationError as exc:
        pytest.fail(f"database is not configured: {exc}")

    engine = create_engine(settings)
    try:
        try:
            async with engine.connect() as connection:
                count = (
                    await connection.execute(
                        text("SELECT count(*) FROM pluto WHERE bbl = :bbl"),
                        {"bbl": CANARY_BBL},
                    )
                ).scalar_one()
                assert count == 1
                zonedist1 = (
                    await connection.execute(
                        text("SELECT zonedist1 FROM pluto WHERE bbl = :bbl"),
                        {"bbl": CANARY_BBL},
                    )
                ).scalar_one()
                assert zonedist1 is not None
                assert zonedist1.strip() != ""
        except (ArgumentError, InterfaceError, OperationalError, OSError) as exc:
            pytest.fail(f"database is not configured: {exc}")
    finally:
        await engine.dispose()
