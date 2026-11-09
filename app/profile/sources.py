"""How sources[].as_of and status are derived — never from live dataset_freshness alone.

Payload as-of dates use the minimum (oldest) applicable capture when combining multiple
values, so we never overstate how fresh the served data is.
"""

from datetime import UTC, date, datetime

from app.schemas.property import Dataset, SourceInfo, SourceStatus


def payload_date_from_timestamp(ts: datetime | None) -> date | None:
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC).date()


def bulk_payload_as_of(latest_succeeded_source_as_of: datetime | None) -> date | None:
    """Bulk ingests (PLUTO, ACRIS reference tables): ingest_runs.source_as_of only."""
    return payload_date_from_timestamp(latest_succeeded_source_as_of)


def per_bbl_payload_as_of(source_as_of: datetime | None) -> date | None:
    """Per-lot fetches: bbl_fetches.source_as_of captured at fetch time."""
    return payload_date_from_timestamp(source_as_of)


def acris_payload_as_of(
    captured_rows_updated_at: datetime | None,
    good_through_dates: list[date],
) -> date | None:
    """ACRIS: minimum good_through_date when present, else the captured fetch timestamp."""
    if good_through_dates:
        return min(good_through_dates)
    return payload_date_from_timestamp(captured_rows_updated_at)


def combine_dob_violations_as_of(left: date | None, right: date | None) -> date | None:
    """BIS and DOB NOW Safety: minimum of the two captured payload dates."""
    if left is None:
        return right
    if right is None:
        return left
    return min(left, right)


def bulk_source_info(
    dataset: Dataset,
    latest_succeeded_source_as_of: datetime | None,
    *,
    status: SourceStatus = SourceStatus.OK,
) -> SourceInfo:
    return SourceInfo(
        dataset=dataset,
        as_of=bulk_payload_as_of(latest_succeeded_source_as_of),
        status=status,
    )


def per_bbl_source_info(
    dataset: Dataset,
    source_as_of: datetime | None,
    *,
    status: SourceStatus,
) -> SourceInfo:
    return SourceInfo(
        dataset=dataset,
        as_of=per_bbl_payload_as_of(source_as_of),
        status=status,
    )


def condo_acris_source_infos() -> list[SourceInfo]:
    """Condo billing lots: ACRIS is not_covered, not ok with an empty list."""
    return [
        SourceInfo(dataset=Dataset.ACRIS_LEGALS, as_of=None, status=SourceStatus.NOT_COVERED),
        SourceInfo(dataset=Dataset.ACRIS_MASTER, as_of=None, status=SourceStatus.NOT_COVERED),
        SourceInfo(dataset=Dataset.ACRIS_PARTIES, as_of=None, status=SourceStatus.NOT_COVERED),
    ]
