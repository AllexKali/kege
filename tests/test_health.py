"""Тесты служебных эндпоинтов: /, /health"""


async def test_health_ok(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_root_ok(client):
    resp = await client.get("/")
    assert resp.status_code == 200
    assert "message" in resp.json()
