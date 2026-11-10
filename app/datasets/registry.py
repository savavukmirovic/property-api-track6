"""Socrata dataset ids, padding styles, and per-source cache TTLs (code registry)."""

from dataclasses import dataclass
from datetime import timedelta

from app.identity import PaddingStyle
from app.schemas.property import Dataset

DOB_SAFETY_VIOLATIONS_KEY = "dob_safety_violations"


@dataclass(frozen=True, slots=True)
class DatasetConfig:
    fetch_key: str
    socrata_id: str
    padding: PaddingStyle | None
    cache_ttl: timedelta
    bulk: bool


def _configs() -> dict[str, DatasetConfig]:
    per_bbl = timedelta(days=7)
    pluto_ttl = timedelta(days=183)
    return {
        Dataset.PLUTO.value: DatasetConfig(
            Dataset.PLUTO.value, "64uk-42ks", "bbl", pluto_ttl, bulk=True
        ),
        Dataset.BUILDING_FOOTPRINTS.value: DatasetConfig(
            Dataset.BUILDING_FOOTPRINTS.value, "5zhs-2jue", "bbl", pluto_ttl, bulk=True
        ),
        Dataset.ACRIS_CODES.value: DatasetConfig(
            Dataset.ACRIS_CODES.value, "7isb-wh4c", None, pluto_ttl, bulk=True
        ),
        Dataset.ACRIS_LEGALS.value: DatasetConfig(
            Dataset.ACRIS_LEGALS.value, "8h5j-fqxa", "unpadded", per_bbl, bulk=False
        ),
        Dataset.ACRIS_MASTER.value: DatasetConfig(
            Dataset.ACRIS_MASTER.value, "bnx9-e6tj", None, per_bbl, bulk=False
        ),
        Dataset.ACRIS_PARTIES.value: DatasetConfig(
            Dataset.ACRIS_PARTIES.value, "636b-3b5g", None, per_bbl, bulk=False
        ),
        Dataset.DOB_VIOLATIONS.value: DatasetConfig(
            Dataset.DOB_VIOLATIONS.value, "3h2n-5cm9", "bis5", per_bbl, bulk=False
        ),
        DOB_SAFETY_VIOLATIONS_KEY: DatasetConfig(
            DOB_SAFETY_VIOLATIONS_KEY, "855j-jady", "unpadded", per_bbl, bulk=False
        ),
        Dataset.ECB_VIOLATIONS.value: DatasetConfig(
            Dataset.ECB_VIOLATIONS.value, "6bgk-3dad", "bis5", per_bbl, bulk=False
        ),
        Dataset.HPD_VIOLATIONS.value: DatasetConfig(
            Dataset.HPD_VIOLATIONS.value, "wvxf-dwi5", "unpadded", per_bbl, bulk=False
        ),
        Dataset.DOB_PERMITS_BIS.value: DatasetConfig(
            Dataset.DOB_PERMITS_BIS.value, "ipu4-2q9a", "bis5", per_bbl, bulk=False
        ),
        Dataset.DOB_PERMITS_NOW.value: DatasetConfig(
            Dataset.DOB_PERMITS_NOW.value, "rbx6-tga4", "unpadded", per_bbl, bulk=False
        ),
    }


REGISTRY: dict[str, DatasetConfig] = _configs()


def get_config(fetch_key: str) -> DatasetConfig:
    try:
        return REGISTRY[fetch_key]
    except KeyError as exc:
        msg = f"unknown fetch_key: {fetch_key!r}"
        raise KeyError(msg) from exc


def cache_ttl(fetch_key: str) -> timedelta:
    return get_config(fetch_key).cache_ttl
