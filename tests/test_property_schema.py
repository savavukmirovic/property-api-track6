from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas.property import PropertyProfile
from tests.factories.property import canary_profile_data, make_canary_profile

CONTRACT_FIELDS: dict[str, set[str]] = {
    "PropertyProfile": {
        "bbl",
        "bin_list",
        "address",
        "borough",
        "zoning",
        "ownership",
        "sales",
        "permits",
        "violations",
        "risk",
        "sources",
    },
    "Zoning": {"district", "overlay", "far_built", "far_max"},
    "Ownership": {"source", "name", "as_of"},
    "Violations": {"dob", "ecb", "hpd"},
    "Risk": {"score", "band", "drivers"},
    "SourceInfo": {"dataset", "as_of"},
}


def _error_locs(exc: ValidationError) -> list[tuple[int | str, ...]]:
    return [error["loc"] for error in exc.errors()]


def test_canary_profile_round_trips_through_json() -> None:
    profile = make_canary_profile()

    assert PropertyProfile.model_validate_json(profile.model_dump_json()) == profile


def test_sale_amount_serialises_as_decimal_string() -> None:
    payload = make_canary_profile().model_dump(mode="json")

    assert payload["sales"][0]["amount"] == "18500000.00"


@pytest.mark.parametrize(
    "bbl",
    [
        "0000000000",
        "6015590019",
        "101559001",
        "10155900190",
        "1015590019.00000000",
        "1O15590019",
        "1\u0660\u0661\u0665\u0665\u0669\u0660\u0660\u0661\u0669",  # Arabic-Indic digits
    ],
)
def test_rejects_malformed_bbl(bbl: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        PropertyProfile.model_validate(canary_profile_data(bbl=bbl))

    assert _error_locs(exc_info.value) == [("bbl",)]


def test_rejects_borough_that_does_not_match_bbl() -> None:
    with pytest.raises(ValidationError, match="does not match BBL"):
        PropertyProfile.model_validate(canary_profile_data(borough="bronx"))


def test_source_as_of_is_null_when_unavailable() -> None:
    data = canary_profile_data()
    data["sources"] = [{"dataset": "pluto", "as_of": None, "status": "unavailable"}]

    profile = PropertyProfile.model_validate(data)

    assert profile.sources[0].as_of is None


def test_rejects_risk_without_drivers() -> None:
    data = canary_profile_data()
    data["risk"]["drivers"] = []

    with pytest.raises(ValidationError) as exc_info:
        PropertyProfile.model_validate(data)

    assert _error_locs(exc_info.value) == [("risk", "drivers")]


@pytest.mark.parametrize("model_name", sorted(CONTRACT_FIELDS))
def test_openapi_schema_marks_every_contract_field_required(model_name: str) -> None:
    schema: dict[str, Any] = PropertyProfile.model_json_schema(mode="serialization")
    model_schema = schema if model_name == "PropertyProfile" else schema["$defs"][model_name]

    assert CONTRACT_FIELDS[model_name] <= set(model_schema["required"])
