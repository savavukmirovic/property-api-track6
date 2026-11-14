import pytest

from app.identity import (
    is_condo_billing_lot,
    is_placeholder_bin,
    is_test_lot,
    normalise_bbl,
    normalise_bbl_string,
    normalise_bin,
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


@pytest.mark.parametrize(
    ("borough", "digit"),
    [
        ("Manhattan", "1"),
        ("NEW YORK", "1"),
        ("KINGS", "3"),
        ("STATEN IS", "5"),
        ("Staten  Island", "5"),
        ("RICHMOND", "5"),
        ("01", "1"),
        (" 4 ", "4"),
    ],
)
def test_borough_spellings_from_sources(borough: str, digit: str) -> None:
    assert normalise_bbl(borough, 1559, 19)[0] == digit


@pytest.mark.parametrize("borough", ["0", "06", "NEW JERSEY", ""])
def test_borough_digit_rejects_invalid_text(borough: str) -> None:
    with pytest.raises(ValueError):
        normalise_bbl(borough, 1, 1)


@pytest.mark.parametrize("lot", ["7501", "7550", "7599"])
def test_condo_billing_lots_are_7501_to_7599(lot: str) -> None:
    assert is_condo_billing_lot(f"101559{lot}")


# 8000-9999 are vacant, utility and air-rights lots in PLUTO (none has a condono).
@pytest.mark.parametrize("lot", ["0019", "1001", "6999", "7500", "8001", "9041"])
def test_unit_ordinary_and_air_rights_lots_are_not_billing_lots(lot: str) -> None:
    assert not is_condo_billing_lot(f"101559{lot}")


@pytest.mark.parametrize(
    ("block", "lot"),
    [
        ("99999", "19"),
        (1559, 99999),
        ("99999", ""),
        ("00000", "00000"),
        (0, 0),
        ("", "19"),
        ("N/A", "19"),
        (None, "19"),
        (1559, None),
        (1559, 100000),
    ],
)
def test_is_test_lot(block: str | int | None, lot: str | int | None) -> None:
    assert is_test_lot(block, lot)


def test_borough_rejects_bool() -> None:
    with pytest.raises(ValueError):
        normalise_bbl(True, 1559, 19)


def _arabic_indic(digits: str) -> str:
    """'1559' -> the same number in Arabic-Indic digits, which str.isdigit() accepts."""
    return "".join(chr(0x0660 + int(d)) for d in digits)


def test_non_ascii_digits_are_rejected() -> None:
    with pytest.raises(ValueError):
        normalise_bbl(_arabic_indic("1"), 1559, 19)
    with pytest.raises(ValueError):
        normalise_bbl(1, _arabic_indic("1559"), 19)
    assert normalise_bin("1" + _arabic_indic("050350")) is None


@pytest.mark.parametrize(("block", "lot"), [("01559", "00019"), (1559, 19), (0, 1)])
def test_real_lots_are_not_test_lots(block: str | int, lot: str | int) -> None:
    assert not is_test_lot(block, lot)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1050350", "1050350"),
        (" 1050350 ", "1050350"),
        (1050350, "1050350"),
        ("1050350.0", "1050350"),
        ("1000000", None),
        ("5000000", None),
        ("0050350", None),
        ("6050350", None),
        ("105035", None),
        ("1050350.5", None),
        ("", None),
        (None, None),
    ],
)
def test_normalise_bin(raw: str | int | None, expected: str | None) -> None:
    assert normalise_bin(raw) == expected
