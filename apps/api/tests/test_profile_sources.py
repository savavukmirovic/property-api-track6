from datetime import UTC, date, datetime

from app.profile.sources import (
    acris_payload_as_of,
    bulk_payload_as_of,
    combine_dob_violations_as_of,
    condo_acris_source_infos,
    payload_date_from_timestamp,
    per_bbl_payload_as_of,
)
from app.schemas.property import Dataset, SourceStatus


def test_payload_date_from_timestamp_uses_utc() -> None:
    ts = datetime(2026, 11, 3, 23, 0, tzinfo=UTC)
    assert payload_date_from_timestamp(ts) == date(2026, 11, 3)


def test_bulk_payload_as_of_uses_ingest_capture_only() -> None:
    ingest = datetime(2026, 8, 1, tzinfo=UTC)
    assert bulk_payload_as_of(ingest) == date(2026, 8, 1)


def test_per_bbl_payload_as_of_uses_fetch_capture_only() -> None:
    fetched = datetime(2026, 11, 3, tzinfo=UTC)
    assert per_bbl_payload_as_of(fetched) == date(2026, 11, 3)


def test_acris_payload_as_of_uses_min_good_through() -> None:
    captured = datetime(2026, 10, 1, tzinfo=UTC)
    assert acris_payload_as_of(captured, [date(2024, 1, 31)]) == date(2024, 1, 31)
    assert acris_payload_as_of(captured, [date(2024, 6, 1), date(2024, 1, 31)]) == date(2024, 1, 31)
    assert acris_payload_as_of(captured, []) == date(2026, 10, 1)


def test_combine_dob_violations_as_of_uses_older() -> None:
    older = date(2026, 11, 1)
    newer = date(2026, 11, 4)
    assert combine_dob_violations_as_of(newer, older) == older


def test_condo_acris_source_infos_are_not_covered() -> None:
    infos = condo_acris_source_infos()
    assert len(infos) == 3
    assert all(i.status == SourceStatus.NOT_COVERED and i.as_of is None for i in infos)
    assert {i.dataset for i in infos} == {
        Dataset.ACRIS_LEGALS,
        Dataset.ACRIS_MASTER,
        Dataset.ACRIS_PARTIES,
    }
