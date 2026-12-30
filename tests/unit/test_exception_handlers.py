import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.core.exception_handlers import install_exception_handlers
from app.core.exceptions import ApiException


class Item(BaseModel):
    name: str
    quantity: int


def _make_app() -> FastAPI:
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/api-error")
    async def api_error():
        raise ApiException("resource not found", status_code=404)

    @app.get("/api-error-default")
    async def api_error_default():
        raise ApiException("bad input")

    @app.post("/validation-error")
    async def validation_error(item: Item):
        return {"name": item.name}

    @app.get("/db-error")
    async def db_error():
        raise SQLAlchemyError("connection lost")

    @app.get("/unhandled-error")
    async def unhandled_error():
        raise RuntimeError("unexpected crash")

    return app


async def test_api_exception_handler():
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api-error")

    assert response.status_code == 404
    assert response.json() == {"code": 404, "msg": "resource not found", "data": None}


async def test_api_exception_default_status_code():
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api-error-default")

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == 400
    assert body["msg"] == "bad input"


async def test_request_validation_error():
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/validation-error", json={"name": "test"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert len(body["data"]) == 1
    assert body["data"][0]["type"] == "missing"
    assert body["data"][0]["loc"] == ["body", "quantity"]
    assert body["data"][0]["input"] == {"name": "test"}


async def test_request_validation_error_is_logged_as_warning(caplog):
    async with AsyncClient(transport=ASGITransport(app=_make_app()), base_url="http://test") as client:
        response = await client.post("/validation-error", json={"name": "test"})

    assert response.status_code == 422
    records = [record for record in caplog.records if record.getMessage().startswith("Request validation error:")]
    assert len(records) == 1
    assert records[0].levelname == "WARNING"


async def test_login_validation_preserves_username_details_but_logs_neither_value(client, caplog):
    username = "a" * 65
    password = "private" * 20
    response = await client.post("/token", json={"username": username, "password": password})

    assert response.status_code == 422
    issues = {error["loc"][-1]: error for error in response.json()["data"]}
    assert issues["username"]["input"] == username
    assert issues["username"]["ctx"]["max_length"] == 64
    assert issues["password"]["input"] == "***"
    assert password not in response.text
    (warning,) = [m for m in caplog.messages if m.startswith("Request validation error:")]
    assert all(field in warning and issue["msg"] in warning for field, issue in issues.items())
    assert all(value not in warning for value in (username, password, "'ctx'", "'input'"))


async def test_many_validation_errors_are_summarized_only_in_logs(client, api, caplog):
    @api.post("/batch")
    async def batch(values: list[int]):
        return values

    response = await client.post("/batch", json=[None] * 1000)

    assert response.status_code == 422
    assert len(response.json()["data"]) == 1000
    assert caplog.messages == ["Request validation error: POST /batch 1000 errors (details omitted)"]


async def test_http_exception_handler_returns_error_response():
    app = _make_app()

    @app.get("/http-error")
    async def http_error():
        raise HTTPException(status_code=404, detail="resource not found")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/http-error")

    assert response.status_code == 404
    assert response.json() == {"code": 404, "msg": "resource not found", "data": None}


@pytest.mark.parametrize(
    "exc",
    [
        pytest.param(
            HTTPException(401, "Could not validate credentials", headers={"WWW-Authenticate": "Bearer"}), id="http"
        ),
        pytest.param(
            ApiException("Could not validate credentials", status_code=401, headers={"WWW-Authenticate": "Bearer"}),
            id="business",
        ),
    ],
)
async def test_http_exception_handler_preserves_headers(exc):
    app = _make_app()

    @app.get("/http-error-with-headers")
    async def http_error_with_headers():
        raise exc

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/http-error-with-headers")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {"code": 401, "msg": "Could not validate credentials", "data": None}


async def test_http_exception_handler_keeps_non_string_detail_as_data():
    app = _make_app()

    @app.get("/http-error-with-object-detail")
    async def http_error_with_object_detail():
        raise HTTPException(status_code=400, detail={"field": "username"})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/http-error-with-object-detail")

    assert response.status_code == 400
    assert response.json() == {"code": 400, "msg": "Bad Request", "data": {"field": "username"}}


async def test_sqlalchemy_error():
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/db-error")

    assert response.status_code == 500
    assert response.json() == {"code": 500, "msg": "Database operation failed", "data": None}


async def test_unhandled_exception_response(caplog):
    transport = ASGITransport(app=_make_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/unhandled-error")

    assert response.status_code == 500
    assert response.json() == {"code": 500, "msg": "Internal server error", "data": None}
    assert not any(record.name == "app.core.exception_handlers" for record in caplog.records)


async def test_streaming_error_after_first_chunk_propagates():
    """After the response starts, an error during streaming must still be raised."""
    app = _make_app()

    async def stream_then_crash():
        yield b"first chunk\n"
        raise RuntimeError("mid-stream crash")

    @app.get("/stream-crash")
    async def stream_crash():
        return StreamingResponse(stream_then_crash(), media_type="text/plain")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with pytest.raises(RuntimeError, match="mid-stream crash"):
            await client.get("/stream-crash")


@pytest.mark.parametrize("body", ['{"username":"alice","password":"RAW_SECRET"}', ["RAW_SECRET"]])
async def test_login_validation_does_not_echo_an_unstructured_body(client, caplog, body):
    response = await client.post("/token", json=body)

    assert response.status_code == 422
    assert "RAW_SECRET" not in response.text
    assert "RAW_SECRET" not in caplog.text
    (issue,) = response.json()["data"]
    assert issue["loc"] == ["body"]
    assert issue["type"] == "model_attributes_type"
    assert issue["input"] == "***"
    assert issue["msg"] in caplog.text


async def test_validation_errors_do_not_expose_passwords_in_logs_or_responses(caplog):
    from app.schemas.auth import LoginRequest

    app = FastAPI()
    install_exception_handlers(app)

    @app.post("/login-validation")
    async def login_validation(body: LoginRequest):
        return {"username": body.username}

    password = "VALIDATION_SECRET_" + "x" * 128
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/login-validation", json={"username": "alice", "password": password})

    assert response.status_code == 422
    assert password not in response.text
    assert password not in caplog.text
    issue = next(item for item in response.json()["data"] if item["loc"] == ["body", "password"])
    assert issue["type"] == "string_too_long"
    assert issue["input"] == "***"


@pytest.mark.parametrize("status_code", [204, 304])
async def test_http_exception_without_body_preserves_headers(status_code):
    app = _make_app()

    @app.get("/empty")
    async def empty():
        raise HTTPException(status_code, headers={"ETag": '"test"'})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/empty")

    assert response.status_code == status_code
    assert response.headers["etag"] == '"test"'
    assert response.content == b""


async def test_invalid_binary_input_returns_validation_error():
    async with AsyncClient(transport=ASGITransport(app=_make_app()), base_url="http://test") as client:
        response = await client.post(
            "/validation-error", content=b"\xff", headers={"Content-Type": "application/octet-stream"}
        )

    assert response.status_code == 422
    assert response.json()["data"][0]["loc"] == ["body"]
