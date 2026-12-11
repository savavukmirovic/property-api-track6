"""The agents tests get a throwaway database migrated by the API's Alembic history."""

from sqlalchemy import create_engine, text

from agents.settings import Settings
from tests.conftest import api_alembic


def test_the_throwaway_database_is_at_the_api_head(migrated_db: Settings) -> None:
    head = api_alembic("heads").split()[0]
    engine = create_engine(migrated_db.database_url)
    try:
        with engine.connect() as connection:
            versions = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert versions.scalars().all() == [head]
            has_table = connection.execute(text("SELECT to_regclass('bbl_fetches') IS NOT NULL"))
            assert has_table.scalar_one() is True
    finally:
        engine.dispose()
