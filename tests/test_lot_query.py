import httpx
import pytest

from app.canary import CANARY_BBL, CANARY_BIN
from app.clients.socrata import SocrataClient
from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY, get_config
from app.fetchers.base import Lot, LotTooLargeError, chunked, fetch_rows, lot_where
from app.schemas.property import Dataset
from tests.conftest import make_settings

CANARY = Lot(bbl=CANARY_BBL, bins=(CANARY_BIN,))


@pytest.mark.parametrize(
    ("fetch_key", "expected"),
    [
        (
            Dataset.DOB_VIOLATIONS.value,
            "(boro IN ('1', 'M') AND block = '01559' AND lot = '00019') OR bin IN ('1050350')",
        ),
        (
            DOB_SAFETY_VIOLATIONS_KEY,
            "(upper(borough) = 'MANHATTAN' AND block = '1559' AND lot = '19') "
            "OR bin IN ('1050350')",
        ),
        (
            Dataset.ECB_VIOLATIONS.value,
            "(boro = '1' AND block = '01559' AND lot = '00019') OR bin IN ('1050350')",
        ),
        (
            Dataset.HPD_VIOLATIONS.value,
            "(boroid = '1' AND block = '1559' AND lot = '19') OR bin IN ('1050350')",
        ),
        (
            Dataset.DOB_PERMITS_BIS.value,
            "(upper(borough) = 'MANHATTAN' AND block = '01559' AND lot = '00019') "
            "OR bin__ IN ('1050350')",
        ),
        (
            Dataset.DOB_PERMITS_NOW.value,
            "(upper(borough) = 'MANHATTAN' AND block = '1559' AND lot = '19') "
            "OR bin IN ('1050350')",
        ),
        (Dataset.ACRIS_LEGALS.value, "(borough = '1' AND block = '1559' AND lot = '19')"),
    ],
)
def test_lot_where_uses_each_datasets_padding_and_borough_format(
    fetch_key: str, expected: str
) -> None:
    assert lot_where(get_config(fetch_key), CANARY) == expected


def test_lot_where_without_bins_matches_block_and_lot_only() -> None:
    where = lot_where(get_config(Dataset.HPD_VIOLATIONS.value), Lot(bbl=CANARY_BBL))
    assert where == "(boroid = '1' AND block = '1559' AND lot = '19')"


def test_lot_where_lists_every_bin_once_sorted() -> None:
    lot = Lot(bbl=CANARY_BBL, bins=("1050351", CANARY_BIN, "1050351"))
    where = lot_where(get_config(Dataset.ECB_VIOLATIONS.value), lot)
    assert where.endswith("bin IN ('1050350', '1050351')")


def test_brooklyn_has_no_letter_alias_because_b_is_ambiguous() -> None:
    where = lot_where(get_config(Dataset.DOB_VIOLATIONS.value), Lot(bbl="3015590019"))
    assert where.startswith("(boro = '3' AND")


def test_staten_island_name() -> None:
    where = lot_where(get_config(Dataset.DOB_PERMITS_NOW.value), Lot(bbl="5015590019"))
    assert "upper(borough) = 'STATEN ISLAND'" in where


@pytest.mark.parametrize("bad_bin", ["1000000", "105035", "1050350' OR '1'='1"])
def test_lot_where_rejects_placeholder_and_injected_bins(bad_bin: str) -> None:
    with pytest.raises(ValueError):
        lot_where(get_config(Dataset.HPD_VIOLATIONS.value), Lot(CANARY_BBL, (bad_bin,)))


def test_lot_where_needs_lot_columns() -> None:
    with pytest.raises(ValueError):
        lot_where(get_config(Dataset.ACRIS_MASTER.value), CANARY)


def test_chunked() -> None:
    assert chunked(["a", "b", "c"], 2) == [["a", "b"], ["c"]]
    assert chunked([], 2) == []


def _paging(total: int, calls: list[dict[str, str]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        calls.append(params)
        offset, limit = int(params["$offset"]), int(params["$limit"])
        rows = [{"n": i} for i in range(offset, min(offset + limit, total))]
        return httpx.Response(200, json=rows)

    return httpx.MockTransport(handler)


async def test_fetch_rows_pages_in_id_order_until_a_short_page() -> None:
    calls: list[dict[str, str]] = []
    async with httpx.AsyncClient(transport=_paging(5, calls)) as http:
        rows = await fetch_rows(
            SocrataClient(http, make_settings()), "wvxf-dwi5", "x = '1'", page_size=2
        )
    assert [r["n"] for r in rows] == [0, 1, 2, 3, 4]
    assert [c["$offset"] for c in calls] == ["0", "2", "4"]
    assert all(c["$order"] == ":id" and c["$where"] == "x = '1'" for c in calls)


async def test_fetch_rows_refuses_to_truncate_a_huge_lot() -> None:
    async with httpx.AsyncClient(transport=_paging(10, [])) as http:
        with pytest.raises(LotTooLargeError):
            await fetch_rows(
                SocrataClient(http, make_settings()),
                "wvxf-dwi5",
                "x = '1'",
                page_size=3,
                max_rows=5,
            )
