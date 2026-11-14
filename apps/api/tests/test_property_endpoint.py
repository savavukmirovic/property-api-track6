import httpx
import pytest

from app.schemas.property import PropertyProfile
from tests.factories.property import CANARY_BBL


@pytest.mark.usefixtures("canary_loaded")
async def test_returns_profile_for_canary_bbl(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/properties/{CANARY_BBL}")

    assert response.status_code == 200
    assert PropertyProfile.model_validate(response.json()).bbl == CANARY_BBL


@pytest.mark.usefixtures("pluto_loaded")
async def test_returns_404_not_found_for_unknown_bbl(client: httpx.AsyncClient) -> None:
    response = await client.get("/properties/1000010001")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_rejects_malformed_bbl_with_validation_error(client: httpx.AsyncClient) -> None:
    response = await client.get("/properties/1015590019.00000000")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_openapi_documents_property_endpoint(client: httpx.AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()

    responses = spec["paths"]["/properties/{bbl}"]["get"]["responses"]
    assert responses["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/PropertyProfile"
    )
    assert responses["404"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ErrorResponse"
    )
    assert responses["503"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ErrorResponse"
    )
