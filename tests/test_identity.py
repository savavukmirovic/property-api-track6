import pytest

from app.identity import (
    is_condo_billing_lot,
    is_placeholder_bin,
    normalise_bbl,
    normalise_bbl_string,
    parse_bbl,
)


def test_normalise_bbl_canonical() -> None:
    assert normalise_bbl(1, 1559, 19) == "1015590019"
    assert normalise_bbl("MN", "1559", "19") == "1015590019"


def test_normalise_bbl_unpadded_and_bis5() -> None:
    assert normalise_bbl(1, 1559, 19, "unpadded") == ("1559", "19")
    assert normalise_bbl(1, 1559, 19, "bis5") == ("01559", "00019")


def test_parse_bbl_round_trip() -> None:
    bbl = "1015590019"
    assert parse_bbl(bbl) == ("1", "01559", "0019")


def test_normalise_bbl_string_pluto_decimal() -> None:
    assert normalise_bbl_string("1015590019.00000000") == "1015590019"
    assert parse_bbl("1015590019.00000000") == ("1", "01559", "0019")


@pytest.mark.parametrize("raw", ["0000000000", "9999999999"])
def test_normalise_bbl_string_rejects_invalid_borough_digit(raw: str) -> None:
    with pytest.raises(ValueError):
        normalise_bbl_string(raw)


def test_is_condo_billing_lot_by_lot_range() -> None:
    assert is_condo_billing_lot("1015597501")
    assert not is_condo_billing_lot("1015590019")


def test_is_condo_billing_lot_by_condono_not_billing_range() -> None:
    assert not is_condo_billing_lot("1015590019")
    assert is_condo_billing_lot("1015590019", condono="1234")


def test_is_placeholder_bin() -> None:
    assert is_placeholder_bin("1000000")
    assert not is_placeholder_bin("1048300")


@pytest.mark.parametrize("block", ["01559", 1559])
def test_normalise_accepts_unpadded_block_from_source(block: str | int) -> None:
    assert normalise_bbl(1, block, 19) == "1015590019"


@pytest.mark.parametrize(
    ("value", "width"),
    [
        ("19.0", 4),
        ("12A", 4),
        (123456, 5),
    ],
)
def test_normalise_bbl_component_rejects_bad_input(value: str | int, width: int) -> None:
    from app.identity import normalise_bbl_component

    with pytest.raises(ValueError):
        normalise_bbl_component(value, width, pad=True)


@pytest.mark.parametrize("borough", [0, 7, 12])
def test_borough_digit_rejects_invalid_int(borough: int) -> None:
    with pytest.raises(ValueError):
        normalise_bbl(borough, 1, 1)
