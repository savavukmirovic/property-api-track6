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
