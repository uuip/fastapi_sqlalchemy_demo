from traceback import extract_tb

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import SQLAlchemyError

from app.main import app
from app.services import user as user_service


async def test_api_exception_handler_returns_business_error_from_existing_endpoint(client):
    response = await client.get("/account/q", params={"energy": 0})

    assert response.status_code == 400
    assert response.json()["code"] == 400
    assert response.json()["msg"] == "demo error"


async def test_validation_exception_handler_returns_422_for_invalid_query(client):
    response = await client.get("/account/q", params={"energy": -1})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "energy"]


async def test_http_exception_handler_returns_uniform_error_response(client):
    response = await client.get("/users/999999")

    assert response.status_code == 404
    assert response.json() == {"code": 404, "msg": "User not found", "data": None}


async def test_not_found_route_returns_uniform_error_response_and_preserves_cors(client):
    response = await client.get("/not-existing-path", headers={"Origin": "http://example.com"})

    assert response.status_code == 404
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.json() == {"code": 404, "msg": "Not Found", "data": None}


async def test_sqlalchemy_exception_handler_returns_500_and_logs_project_trace(
    client, caplog, monkeypatch: pytest.MonkeyPatch
):
    async def broken_add_account(_session):
        raise SQLAlchemyError("integration database failure")

    monkeypatch.setattr(user_service, "create_random_user", broken_add_account)

    response = await client.post("/account/add")

    assert response.status_code == 500
    assert response.json()["msg"] == "Database operation failed"
    db_errors = [record for record in caplog.records if record.getMessage().startswith("Database operation error:")]
    assert len(db_errors) == 1
    assert db_errors[0].exc_info is not None
    assert db_errors[0].exc_info[1].args == ("integration database failure",)
    assert db_errors[0].exc_info[2] is not None
    frames = extract_tb(db_errors[0].exc_info[2])
    assert any(frame.filename.endswith("app/api/account.py") and frame.name == "add_account" for frame in frames)


async def test_unhandled_exception_returns_500_logs_request_once_and_preserves_cors(
    db_session,
    caplog,
    monkeypatch: pytest.MonkeyPatch,
):
    async def broken_add_account(_session):
        raise RuntimeError("integration unexpected failure")

    monkeypatch.setattr(user_service, "create_random_user", broken_add_account)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/account/add", headers={"Origin": "http://example.com"})

    assert response.status_code == 500
    assert response.json()["msg"] == "Internal server error"
    assert response.headers["access-control-allow-origin"] == "*"
    unhandled_errors = [
        record for record in caplog.records if record.getMessage() == "Unhandled error: POST /account/add"
    ]
    assert len(unhandled_errors) == 1
    assert unhandled_errors[0].exc_info is not None


async def test_unhandled_exception_reaches_asgi_server(client, monkeypatch):
    async def crash(_session):
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr(user_service, "create_random_user", crash)
    with pytest.raises(RuntimeError, match="unexpected failure") as raised:
        await client.post("/account/add")
    frames = extract_tb(raised.value.__traceback__)
    assert any(frame.filename.endswith("app/api/account.py") and frame.name == "add_account" for frame in frames)
