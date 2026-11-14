import re

import httpx


async def test_ready_reports_postgis_version_when_database_is_up(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert re.fullmatch(r"3\.\d+\.\d+.*", body["postgis_version"])


async def test_ready_returns_503_db_unavailable_when_database_is_unreachable(
    client_without_db: httpx.AsyncClient,
) -> None:
    response = await client_without_db.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "db_unavailable"
