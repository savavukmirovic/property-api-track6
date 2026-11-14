"""How sources[].as_of and status are derived — never from live dataset_freshness alone.

Payload as-of dates use the minimum (oldest) applicable capture when combining multiple
values, so we never overstate how fresh the served data is.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY
from app.schemas.property import Dataset, SourceInfo, SourceStatus
from app.services.lot_fetch import FetchOutcome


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


_BULK_DATASETS = frozenset({Dataset.PLUTO, Dataset.BUILDING_FOOTPRINTS, Dataset.ACRIS_CODES})
_ACRIS_DATASETS = frozenset({Dataset.ACRIS_LEGALS, Dataset.ACRIS_MASTER, Dataset.ACRIS_PARTIES})


def _outcome_info(dataset: Dataset, outcome: FetchOutcome | None) -> SourceInfo:
    """A per-lot source from its fetch outcome; a missing outcome means it was never fetched.

    An unavailable outcome keeps the as_of of its last good capture when there is one.
    """
    if outcome is None:
        return SourceInfo(dataset=dataset, as_of=None, status=SourceStatus.UNAVAILABLE)
    return per_bbl_source_info(dataset, outcome.source_as_of, status=outcome.status)


def _combined_dob_violations_info(
    bis: FetchOutcome | None, safety: FetchOutcome | None
) -> SourceInfo:
    """DOB violations come from two fetches (BIS and DOB NOW Safety) behind one dataset."""
    parts = (bis, safety)
    if any(p is None or p.status is SourceStatus.UNAVAILABLE for p in parts):
        status = SourceStatus.UNAVAILABLE
    elif any(p is not None and p.status is SourceStatus.NOT_COVERED for p in parts):
        status = SourceStatus.NOT_COVERED
    else:
        status = SourceStatus.OK
    as_of = combine_dob_violations_as_of(
        per_bbl_payload_as_of(bis.source_as_of if bis is not None else None),
        per_bbl_payload_as_of(safety.source_as_of if safety is not None else None),
    )
    return SourceInfo(dataset=Dataset.DOB_VIOLATIONS, as_of=as_of, status=status)


def build_sources(
    bulk_as_of: Mapping[str, datetime | None],
    outcomes: dict[str, FetchOutcome],
    acris_codes_loaded: bool,
) -> list[SourceInfo]:
    """One SourceInfo per ``Dataset`` member, in enum order.

    ``bulk_as_of`` maps a dataset value (``Dataset.PLUTO.value`` and so on) to the
    ``source_as_of`` of the latest full, non-dry-run, succeeded ingest of that bulk dataset,
    or ``None``. A key that is absent counts as ``None``. Only ``pluto``,
    ``building_footprints`` and ``acris_codes`` are read from it.

    ``outcomes`` maps a fetch key to the lot's ``FetchOutcome``. A fetch key that is absent
    is reported ``unavailable`` with no as_of, since the source was not fetched.

    - Bulk datasets: ``ok`` with the as_of date, or ``unavailable`` with no as_of when no full
      load has succeeded.
    - ACRIS legals, master and parties all follow the ``acris_legals`` outcome (one fetch
      writes all three) and are ``unavailable`` when the ACRIS codes are not loaded.
    - ``dob_violations`` combines the ``dob_violations`` (BIS) and ``dob_safety_violations``
      (DOB NOW Safety) outcomes: unavailable if either is, as_of the older of the two.
    - ECB, HPD and both permit sources follow their own outcome.
    """
    sources: list[SourceInfo] = []
    for dataset in Dataset:
        if dataset in _BULK_DATASETS:
            loaded = bulk_as_of.get(dataset.value)
            status = SourceStatus.OK if loaded is not None else SourceStatus.UNAVAILABLE
            sources.append(bulk_source_info(dataset, loaded, status=status))
        elif dataset in _ACRIS_DATASETS:
            info = _outcome_info(dataset, outcomes.get(Dataset.ACRIS_LEGALS.value))
            if not acris_codes_loaded:
                info = info.model_copy(update={"status": SourceStatus.UNAVAILABLE})
            sources.append(info)
        elif dataset is Dataset.DOB_VIOLATIONS:
            sources.append(
                _combined_dob_violations_info(
                    outcomes.get(Dataset.DOB_VIOLATIONS.value),
                    outcomes.get(DOB_SAFETY_VIOLATIONS_KEY),
                )
            )
        else:
            sources.append(_outcome_info(dataset, outcomes.get(dataset.value)))
    return sources


def condo_acris_source_infos() -> list[SourceInfo]:
    """Condo billing lots: ACRIS is not_covered, not ok with an empty list."""
    return [
        SourceInfo(dataset=Dataset.ACRIS_LEGALS, as_of=None, status=SourceStatus.NOT_COVERED),
        SourceInfo(dataset=Dataset.ACRIS_MASTER, as_of=None, status=SourceStatus.NOT_COVERED),
        SourceInfo(dataset=Dataset.ACRIS_PARTIES, as_of=None, status=SourceStatus.NOT_COVERED),
    ]
