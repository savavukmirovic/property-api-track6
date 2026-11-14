"""Builders for ``FetchOutcome`` and the bulk as-of mapping used by ``build_sources`` tests."""

from datetime import UTC, datetime

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY
from app.schemas.property import Dataset, SourceStatus
from app.services.lot_fetch import FetchOutcome

BULK_DATASETS = (Dataset.PLUTO, Dataset.BUILDING_FOOTPRINTS, Dataset.ACRIS_CODES)
FETCH_KEYS = (
    Dataset.ACRIS_LEGALS.value,
    Dataset.DOB_VIOLATIONS.value,
    DOB_SAFETY_VIOLATIONS_KEY,
    Dataset.ECB_VIOLATIONS.value,
    Dataset.HPD_VIOLATIONS.value,
    Dataset.DOB_PERMITS_BIS.value,
    Dataset.DOB_PERMITS_NOW.value,
)

CAPTURED = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def make_outcome(
    fetch_key: str,
    *,
    status: SourceStatus = SourceStatus.OK,
    source_as_of: datetime | None = CAPTURED,
) -> FetchOutcome:
    return FetchOutcome(
        fetch_key=fetch_key,
        status=status,
        refreshed=False,
        row_count=1,
        source_as_of=source_as_of,
    )


def make_outcomes(
    overrides: dict[str, FetchOutcome] | None = None,
) -> dict[str, FetchOutcome]:
    """An ok outcome for every per-lot fetch key, captured at ``CAPTURED``."""
    outcomes = {key: make_outcome(key) for key in FETCH_KEYS}
    outcomes.update(overrides or {})
    return outcomes


def make_bulk_as_of(
    overrides: dict[str, datetime | None] | None = None,
) -> dict[str, datetime | None]:
    """A loaded as-of for every bulk dataset, each on a different date."""
    loaded: dict[str, datetime | None] = {
        Dataset.PLUTO.value: datetime(2026, 8, 1, tzinfo=UTC),
        Dataset.BUILDING_FOOTPRINTS.value: datetime(2026, 9, 2, tzinfo=UTC),
        Dataset.ACRIS_CODES.value: datetime(2026, 10, 3, tzinfo=UTC),
    }
    loaded.update(overrides or {})
    return loaded
