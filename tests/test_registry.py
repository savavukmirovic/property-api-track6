"""Per-dataset padding styles, pinned to the evidence in the app/identity.py docstring.

A wrong style on a text block/lot column returns an empty result, so the building looks
clean. DOB NOW permits (rbx6-tga4) was registered as bis5 and returned no rows for the
canary until this was checked against live data.
"""

import json
from pathlib import Path

import pytest

from app.canary import CANARY_BBL, CANARY_BIN
from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY, get_config
from app.identity import normalise_bbl, parse_bbl
from app.schemas.property import Dataset


@pytest.mark.parametrize(
    ("fetch_key", "socrata_id", "padding"),
    [
        (Dataset.DOB_VIOLATIONS.value, "3h2n-5cm9", "bis5"),
        (DOB_SAFETY_VIOLATIONS_KEY, "855j-jady", "unpadded"),
        (Dataset.ECB_VIOLATIONS.value, "6bgk-3dad", "bis5"),
        (Dataset.HPD_VIOLATIONS.value, "wvxf-dwi5", "unpadded"),
        (Dataset.DOB_PERMITS_BIS.value, "ipu4-2q9a", "bis5"),
        (Dataset.DOB_PERMITS_NOW.value, "rbx6-tga4", "unpadded"),
        (Dataset.ACRIS_LEGALS.value, "8h5j-fqxa", "unpadded"),
    ],
)
def test_padding_style_matches_source_evidence(
    fetch_key: str, socrata_id: str, padding: str
) -> None:
    config = get_config(fetch_key)
    assert config.socrata_id == socrata_id
    assert config.padding == padding


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "socrata"

# Datasets whose block/lot columns are text, so padding decides whether a query matches.
# Number-column datasets (855j-jady, wvxf-dwi5, 8h5j-fqxa) match either style; only the
# pin above guards those.
TEXT_COLUMN_FETCH_KEYS = [
    Dataset.DOB_VIOLATIONS.value,
    Dataset.ECB_VIOLATIONS.value,
    Dataset.DOB_PERMITS_BIS.value,
    Dataset.DOB_PERMITS_NOW.value,
]


@pytest.mark.parametrize("fetch_key", TEXT_COLUMN_FETCH_KEYS)
def test_registry_padding_reproduces_the_recorded_canary_block_and_lot(fetch_key: str) -> None:
    """Fails if the registry style is swapped: the query would not match the source row."""
    config = get_config(fetch_key)
    assert config.padding in ("unpadded", "bis5")
    rows = json.loads((FIXTURES / f"{config.socrata_id}.json").read_text(encoding="utf-8"))
    canary = next(r for r in rows if r.get("bin", r.get("bin__")) == CANARY_BIN)
    _, block, lot = parse_bbl(CANARY_BBL)
    assert normalise_bbl(1, block, lot, config.padding) == (canary["block"], canary["lot"])


def test_unknown_fetch_key_is_rejected() -> None:
    with pytest.raises(KeyError):
        get_config("not_a_dataset")
