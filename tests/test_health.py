import httpx


async def test_health_reports_ok(client_without_db: httpx.AsyncClient) -> None:
    response = await client_without_db.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
