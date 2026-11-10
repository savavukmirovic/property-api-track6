from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def test_core_tables_exist(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN (
                'pluto', 'building_footprints', 'acris_codes', 'acris_legals',
                'acris_master', 'acris_parties', 'dob_violations', 'ecb_violations',
                'hpd_violations', 'dob_permits', 'bbl_fetches', 'dataset_freshness',
                'ingest_runs'
              )
            ORDER BY table_name
            """
        )
    )
    names = [row[0] for row in result]
    assert len(names) == 13


async def test_building_footprints_uses_upstream_mappluto_bbl_column(
    db_session: AsyncSession,
) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'building_footprints'
            """
        )
    )
    columns = {row[0] for row in result}

    assert "mappluto_bbl" in columns
    assert "mpluto_bbl" not in columns
