"""Per-source cache windows: how long a lot's fetched records are served before a refetch."""

from datetime import timedelta

import pytest

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY, REGISTRY, cache_ttl
from app.schemas.property import Dataset


@pytest.mark.parametrize(
    "fetch_key",
    [
        Dataset.DOB_PERMITS_BIS.value,
        Dataset.DOB_PERMITS_NOW.value,
        Dataset.DOB_VIOLATIONS.value,
        DOB_SAFETY_VIOLATIONS_KEY,
        Dataset.ECB_VIOLATIONS.value,
        Dataset.HPD_VIOLATIONS.value,
    ],
)
def test_city_agency_sources_are_refetched_after_one_day(fetch_key: str) -> None:
    assert cache_ttl(fetch_key) == timedelta(days=1)


@pytest.mark.parametrize(
    "fetch_key",
    [Dataset.ACRIS_LEGALS.value, Dataset.ACRIS_MASTER.value, Dataset.ACRIS_PARTIES.value],
)
def test_acris_sources_stay_at_seven_days(fetch_key: str) -> None:
    assert cache_ttl(fetch_key) == timedelta(days=7)


def test_bulk_datasets_stay_at_183_days() -> None:
    bulk = {key: cache_ttl(key) for key, config in REGISTRY.items() if config.bulk}

    assert set(bulk) == {
        Dataset.PLUTO.value,
        Dataset.BUILDING_FOOTPRINTS.value,
        Dataset.ACRIS_CODES.value,
    }
    assert set(bulk.values()) == {timedelta(days=183)}
