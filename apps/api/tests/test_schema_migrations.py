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


async def test_per_lot_tables_are_unique_per_lot_not_per_source_record(
    db_session: AsyncSession,
) -> None:
    """0010: (bbl, <source key>) is unique; the source-only primary keys are gone."""
    expected = {
        "dob_violations_lot_key": "(bbl, source, violation_id) NULLS NOT DISTINCT",
        "ecb_violations_lot_key": "(bbl, ecb_violation_number) NULLS NOT DISTINCT",
        "hpd_violations_lot_key": "(bbl, violationid) NULLS NOT DISTINCT",
        "dob_permits_lot_key": "(bbl, source, permit_id) NULLS NOT DISTINCT",
    }
    result = await db_session.execute(
        text(
            """
            SELECT indexname, indexdef FROM pg_indexes
            WHERE schemaname = 'public' AND indexname = ANY(:names)
            """
        ),
        {"names": list(expected)},
    )
    indexes = {row.indexname: row.indexdef for row in result}
    assert set(indexes) == set(expected)
    for name, columns in expected.items():
        assert indexes[name].startswith("CREATE UNIQUE INDEX")
        assert indexes[name].endswith(columns)

    old_pkeys = (
        await db_session.execute(
            text(
                """
                SELECT conname FROM pg_constraint
                WHERE contype = 'p' AND conrelid::regclass::text = ANY(:tables)
                """
            ),
            {"tables": ["dob_violations", "ecb_violations", "hpd_violations", "dob_permits"]},
        )
    ).scalars()
    assert list(old_pkeys) == []
