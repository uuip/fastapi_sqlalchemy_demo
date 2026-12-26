from traceback import extract_tb
from typing import Annotated

import pytest
from fastapi import HTTPException, Query
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import ApiException


@pytest.fixture(autouse=True)
def error_routes(api):
    @api.get("/business")
    async def business(value: Annotated[int, Query(ge=0)]):
        raise ApiException("demo error")

    @api.get("/missing")
    async def missing():
        raise HTTPException(404, "Item not found")

    @api.post("/database")
    async def database():
        raise SQLAlchemyError("integration database failure")

    @api.post("/crash")
    async def crash():
        raise RuntimeError("unexpected failure")


async def test_api_exception_handler_returns_business_error_from_existing_endpoint(client):
    response = await client.get("/business", params={"value": 0})

    assert response.status_code == 400
    assert response.json()["code"] == 400
    assert response.json()["msg"] == "demo error"


async def test_validation_exception_handler_returns_422_for_invalid_query(client):
    response = await client.get("/business", params={"value": -1})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "value"]


async def test_http_exception_handler_returns_uniform_error_response(client):
    response = await client.get("/missing")

    assert response.status_code == 404
    assert response.json() == {"code": 404, "msg": "Item not found", "data": None}


async def test_not_found_route_returns_uniform_error_response_and_preserves_cors(client):
    response = await client.get("/not-existing-path", headers={"Origin": "http://example.com"})

    assert response.status_code == 404
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.json() == {"code": 404, "msg": "Not Found", "data": None}


async def test_sqlalchemy_exception_handler_returns_500_and_logs_project_trace(client, caplog):
    response = await client.post("/database")

    assert response.status_code == 500
    assert response.json()["msg"] == "Database operation failed"
    db_errors = [record for record in caplog.records if record.getMessage().startswith("Database operation error:")]
    assert len(db_errors) == 1
    assert db_errors[0].exc_info is not None
    assert db_errors[0].exc_info[1].args == ("integration database failure",)
    assert db_errors[0].exc_info[2] is not None
    frames = extract_tb(db_errors[0].exc_info[2])
    assert any(frame.filename == __file__ and frame.name == "database" for frame in frames)


async def test_unhandled_exception_returns_500_without_duplicate_log_and_preserves_cors(app, caplog):
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/crash", headers={"Origin": "http://example.com"})

    assert response.status_code == 500
    assert response.json() == {"code": 500, "msg": "Internal server error", "data": None}
    assert response.headers["access-control-allow-origin"] == "*"
    assert not any(record.name == "app.core.exception_handlers" for record in caplog.records)


async def test_unhandled_exception_reaches_asgi_server(client):
    with pytest.raises(RuntimeError, match="unexpected failure") as raised:
        await client.post("/crash")
    frames = extract_tb(raised.value.__traceback__)
    assert any(frame.filename == __file__ and frame.name == "crash" for frame in frames)
