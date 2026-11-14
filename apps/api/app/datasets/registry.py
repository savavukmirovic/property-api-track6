"""Socrata dataset ids, padding styles, and per-source cache TTLs (code registry)."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from app.identity import PaddingStyle
from app.schemas.property import Dataset

DOB_SAFETY_VIOLATIONS_KEY = "dob_safety_violations"

# How a dataset writes the borough (live distinct values, 2026-11-10):
#   digit            '1'..'5' (ECB, HPD boroid, ACRIS Legals)
#   digit_or_letter  '1'..'5', plus 'M'/'Q'/'S' on a few legacy rows (DOB BIS violations).
#                    'B' is also used and is ambiguous (Bronx or Brooklyn), so it is never
#                    matched by block/lot; those rows are still found by BIN.
#   name             'MANHATTAN' or 'Manhattan', mixed case even within one dataset
#                    (DOB NOW permits), so it is compared with upper().
BoroughFormat = Literal["digit", "digit_or_letter", "name"]


@dataclass(frozen=True, slots=True)
class LotColumns:
    """Where a per-lot dataset keeps borough, block, lot and (optionally) BIN."""

    borough: str
    borough_format: BoroughFormat
    block: str
    lot: str
    bin: str | None


@dataclass(frozen=True, slots=True)
class DatasetConfig:
    fetch_key: str
    socrata_id: str
    padding: PaddingStyle | None
    cache_ttl: timedelta
    bulk: bool
    lot_columns: LotColumns | None = None


def _configs() -> dict[str, DatasetConfig]:
    # ACRIS lags about six weeks, so a lot's records rarely change within a week.
    acris_ttl = timedelta(days=7)
    # DOB, ECB and HPD records change daily: a new violation or permit must show within a day.
    daily_ttl = timedelta(days=1)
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
            Dataset.ACRIS_LEGALS.value,
            "8h5j-fqxa",
            "unpadded",
            acris_ttl,
            bulk=False,
            lot_columns=LotColumns("borough", "digit", "block", "lot", bin=None),
        ),
        Dataset.ACRIS_MASTER.value: DatasetConfig(
            Dataset.ACRIS_MASTER.value, "bnx9-e6tj", None, acris_ttl, bulk=False
        ),
        Dataset.ACRIS_PARTIES.value: DatasetConfig(
            Dataset.ACRIS_PARTIES.value, "636b-3b5g", None, acris_ttl, bulk=False
        ),
        Dataset.DOB_VIOLATIONS.value: DatasetConfig(
            Dataset.DOB_VIOLATIONS.value,
            "3h2n-5cm9",
            "bis5",
            daily_ttl,
            bulk=False,
            lot_columns=LotColumns("boro", "digit_or_letter", "block", "lot", "bin"),
        ),
        DOB_SAFETY_VIOLATIONS_KEY: DatasetConfig(
            DOB_SAFETY_VIOLATIONS_KEY,
            "855j-jady",
            "unpadded",
            daily_ttl,
            bulk=False,
            lot_columns=LotColumns("borough", "name", "block", "lot", "bin"),
        ),
        Dataset.ECB_VIOLATIONS.value: DatasetConfig(
            Dataset.ECB_VIOLATIONS.value,
            "6bgk-3dad",
            "bis5",
            daily_ttl,
            bulk=False,
            lot_columns=LotColumns("boro", "digit", "block", "lot", "bin"),
        ),
        Dataset.HPD_VIOLATIONS.value: DatasetConfig(
            Dataset.HPD_VIOLATIONS.value,
            "wvxf-dwi5",
            "unpadded",
            daily_ttl,
            bulk=False,
            lot_columns=LotColumns("boroid", "digit", "block", "lot", "bin"),
        ),
        Dataset.DOB_PERMITS_BIS.value: DatasetConfig(
            Dataset.DOB_PERMITS_BIS.value,
            "ipu4-2q9a",
            "bis5",
            daily_ttl,
            bulk=False,
            lot_columns=LotColumns("borough", "name", "block", "lot", "bin__"),
        ),
        Dataset.DOB_PERMITS_NOW.value: DatasetConfig(
            Dataset.DOB_PERMITS_NOW.value,
            "rbx6-tga4",
            "unpadded",
            daily_ttl,
            bulk=False,
            lot_columns=LotColumns("borough", "name", "block", "lot", "bin"),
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
