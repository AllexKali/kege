"""Доступность интерактивной документации API (Swagger/OpenAPI).

В продакшене документация выключена (``DOCS_ENABLED=false``), чтобы не отдавать
наружу полное описание эндпоинтов. Эти тесты фиксируют поведение фабрики
``create_app``.
"""
import httpx

from app.main import create_app


def test_docs_enabled_exposes_swagger():
    application = create_app(docs_enabled=True)
    assert application.docs_url == "/docs"
    assert application.redoc_url == "/redoc"
    assert application.openapi_url == "/openapi.json"


def test_docs_disabled_hides_swagger():
    application = create_app(docs_enabled=False)
    assert application.docs_url is None
    assert application.redoc_url is None
    assert application.openapi_url is None


async def test_docs_returns_200_when_enabled():
    application = create_app(docs_enabled=True)
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        assert (await client.get("/docs")).status_code == 200
        assert (await client.get("/openapi.json")).status_code == 200


async def test_docs_returns_404_when_disabled():
    application = create_app(docs_enabled=False)
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404
