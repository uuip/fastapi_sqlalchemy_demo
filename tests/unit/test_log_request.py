import logging
import threading
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Form, Request, UploadFile
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.core.logging import LogContentFilter, log_request


class Payload(BaseModel):
    name: str


@pytest.fixture
async def client():
    app = FastAPI()
    app.state.main_thread_id = threading.get_ident()

    def marker() -> str:
        return "ok"

    @app.post("/logged", dependencies=[Depends(log_request)])
    @app.post("/unlogged")
    async def submit(payload: Payload):
        return {"name": payload.name}

    @app.post("/plain-marker")
    @app.post("/logged-marker", dependencies=[Depends(log_request)])
    async def submit_with_marker(payload: Payload, marker_value: Annotated[str, Depends(marker)]):
        return {"name": payload.name, "marker": marker_value}

    @app.post("/plain")
    async def plain(payload: Payload):
        return {"name": payload.name}

    @app.get("/items", dependencies=[Depends(log_request)])
    async def list_items():
        return {"ok": True}

    @app.post("/sync", dependencies=[Depends(log_request)])
    def sync_endpoint(payload: Payload):
        return {"name": payload.name}

    @app.post("/sync-thread", dependencies=[Depends(log_request)])
    def sync_thread_endpoint(payload: Payload):
        return {"same_thread": threading.get_ident() == app.state.main_thread_id}

    @app.post("/with-request", dependencies=[Depends(log_request)])
    async def with_request(payload: Payload, request: Request):
        return {"name": payload.name, "method": request.method}

    @app.delete("/items/{item_id}", dependencies=[Depends(log_request)])
    async def delete_item(item_id: int):
        return {"deleted": item_id}

    @app.post("/form", dependencies=[Depends(log_request)])
    async def form(name: Annotated[str, Form()]):
        return name

    @app.post("/upload", dependencies=[Depends(log_request)])
    async def upload(file: UploadFile):
        return {"filename": file.filename, "size": len(await file.read())}

    @app.put("/search", dependencies=[Depends(log_request)])
    @app.patch("/search", dependencies=[Depends(log_request)])
    @app.post("/search", dependencies=[Depends(log_request)])
    async def search(payload: Payload):
        return {"name": payload.name}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_log_request_enabled_on_one_route(client, request_logs):
    response = await client.post("/logged", json={"name": "Alice"})

    assert response.status_code == 200
    assert response.json() == {"name": "Alice"}
    assert request_logs.messages == ["POST /logged body: {'name': 'Alice'}"]


async def test_log_request_does_not_affect_another_route_on_the_same_function(client, request_logs):
    response = await client.post("/unlogged", json={"name": "Alice"})

    assert response.status_code == 200
    assert response.json() == {"name": "Alice"}
    assert request_logs.messages == []


async def test_log_request_works_alongside_parameter_dependencies(client, request_logs):
    response = await client.post("/logged-marker", json={"name": "Bob"})

    assert response.status_code == 200
    assert response.json() == {"name": "Bob", "marker": "ok"}
    assert request_logs.messages == ["POST /logged-marker body: {'name': 'Bob'}"]


async def test_unlogged_route_keeps_its_parameter_dependencies(client, request_logs):
    response = await client.post("/plain-marker", json={"name": "Bob"})

    assert response.status_code == 200
    assert response.json() == {"name": "Bob", "marker": "ok"}
    assert request_logs.messages == []


async def test_log_request_does_not_run_without_dependency(client, request_logs):
    response = await client.post("/plain", json={"name": "Charlie"})

    assert response.status_code == 200
    assert response.json() == {"name": "Charlie"}
    assert request_logs.messages == []


async def test_log_request_skips_get_without_query(client, request_logs):
    response = await client.get("/items")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert request_logs.messages == []


async def test_log_request_logs_get_query_params(client, request_logs):
    response = await client.get("/items", params={"q": "hello", "page": "2"})

    assert response.status_code == 200
    assert request_logs.messages == ["GET /items query: {'q': 'hello', 'page': '2'}"]


async def test_log_request_supports_sync_routes(client, request_logs):
    response = await client.post("/sync", json={"name": "Dana"})

    assert response.status_code == 200
    assert response.json() == {"name": "Dana"}
    assert request_logs.messages == ["POST /sync body: {'name': 'Dana'}"]


async def test_log_request_keeps_sync_routes_in_threadpool(client):
    response = await client.post("/sync-thread", json={"name": "Eve"})

    assert response.status_code == 200
    assert response.json() == {"same_thread": False}


async def test_log_request_reuses_explicit_request_param(client, request_logs):
    response = await client.post("/with-request", json={"name": "Frank"})

    assert response.status_code == 200
    assert response.json() == {"name": "Frank", "method": "POST"}
    assert request_logs.messages == ["POST /with-request body: {'name': 'Frank'}"]


async def test_log_request_logs_delete_query_params(client, request_logs):
    response = await client.delete("/items/42", params={"force": "true"})

    assert response.status_code == 200
    assert response.json() == {"deleted": 42}
    assert request_logs.messages == ["DELETE /items/42 query: {'force': 'true'}"]


async def test_log_request_skips_delete_without_query(client, request_logs):
    response = await client.delete("/items/7")

    assert response.status_code == 200
    assert request_logs.messages == []


async def test_log_request_logs_post_query_and_body(client, request_logs):
    response = await client.post("/search", params={"page": "2"}, json={"name": "Gina"})

    assert response.status_code == 200
    assert response.json() == {"name": "Gina"}
    assert request_logs.messages == [
        "POST /search query: {'page': '2'}",
        "POST /search body: {'name': 'Gina'}",
    ]


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "application/json"}, {"Content-Type": "text/plain"}])
async def test_log_request_skips_empty_body_but_keeps_query(client, request_logs, headers):
    response = await client.post("/search?page=2", headers=headers)

    assert response.status_code == 422
    assert request_logs.messages == ["POST /search query: {'page': '2'}"]


async def test_log_request_skips_empty_body_without_content_length(client, request_logs):
    request = client.build_request("POST", "/search")
    request.headers.pop("content-length", None)
    response = await client.send(request)

    assert response.status_code == 422
    assert request_logs.messages == []


async def test_log_request_redacts_sensitive_fields_without_changing_the_request(client, request_logs):
    payload = {
        "name": "visible-name",
        "password": "BODY_SECRET",
        "nested": [{"Access_Token": "NESTED_SECRET", "label": "visible-label"}],
    }

    response = await client.post("/search", params={"token": "QUERY_SECRET", "q": "visible-query"}, json=payload)

    assert response.json() == {"name": "visible-name"}
    assert len(request_logs.messages) == 2
    recorded = request_logs.text
    assert all(secret not in recorded for secret in ("BODY_SECRET", "NESTED_SECRET", "QUERY_SECRET"))
    assert "visible-name" in recorded
    assert "visible-label" in recorded
    assert "visible-query" in recorded
    assert payload["password"] == "BODY_SECRET"


@pytest.mark.parametrize("key", ["password[]", "PassWord[0]", "user[access_token]", "auth.api-key", "%74oken[]"])
async def test_log_request_masks_nested_query_credentials(client, request_logs, key):
    response = await client.get("/items", params=[(key, "first-secret"), (key, "second-secret"), ("token_count", "3")])

    assert response.status_code == 200
    assert request_logs.messages == [f"GET /items query: {{'{key}': '***', 'token_count': '3'}}"]


async def test_log_request_leaves_form_values_to_fastapi(client, request_logs):
    response = await client.post("/form", data={"name": "form-value"})
    assert response.json() == "form-value"
    assert request_logs.messages == ["POST /form body (non-JSON)"]


async def test_log_request_does_not_consume_uploaded_files(client, request_logs):
    response = await client.post("/upload", files={"file": ("hello.txt", b"hello", "text/plain")})
    assert response.json() == {"filename": "hello.txt", "size": 5}
    assert request_logs.messages == ["POST /upload body (non-JSON)"]


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/example+json"}])
async def test_log_request_respects_strict_json_content_type(client, request_logs, headers):
    response = await client.post("/search", content=b'{"name":"not-for-logs"}', headers=headers)

    assert response.status_code == 422
    assert request_logs.messages == ["POST /search body (non-JSON)"]


@pytest.mark.parametrize("method", ["PUT", "PATCH"])
async def test_log_request_handles_json_media_types(client, request_logs, method):
    response = await client.request(
        method, "/search", json={"name": "Pat"}, headers={"Content-Type": "application/merge-patch+json; charset=utf-8"}
    )
    assert response.json() == {"name": "Pat"}
    assert request_logs.messages == [f"{method} /search body: {{'name': 'Pat'}}"]


async def test_log_request_skips_body_when_info_is_disabled(caplog):
    request = Request({"type": "http", "method": "POST", "path": "/search", "headers": [], "query_string": b"q=1"})
    with caplog.at_level(logging.WARNING, logger="app.core.logging"):
        await log_request(request)
    assert caplog.messages == []


async def test_log_request_preserves_repeated_query_params(client, request_logs):
    response = await client.get("/items", params=[("tag", "a"), ("tag", "b"), ("page", "1"), ("tag", "c")])

    assert response.status_code == 200
    assert request_logs.messages == ["GET /items query: {'tag': ['a', 'b', 'c'], 'page': '1'}"]


@pytest.mark.parametrize("body", [b'{"token":"private"', b"\xffprivate"])
async def test_log_request_does_not_print_or_consume_malformed_json(body, request_logs):
    app = FastAPI()

    @app.post("/raw", dependencies=[Depends(log_request)])
    async def read_raw(request: Request):
        return (await request.body()).hex()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/raw", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 200
    assert response.json() == body.hex()
    assert request_logs.messages == ["POST /raw body (non-JSON)"]


async def test_log_request_omits_oversized_json_body(client, request_logs):
    large_name = "x" * (64 * 1024 + 10)
    response = await client.post("/logged", json={"name": large_name})

    assert response.status_code == 200
    assert response.json() == {"name": large_name}
    assert len(request_logs.messages) == 1
    assert request_logs.messages[0].endswith("bytes, omitted)")


async def test_log_request_nested_long_string_is_redacted_by_console_filter(request_logs):
    app = FastAPI()

    @app.post("/nested", dependencies=[Depends(log_request)])
    async def nested(payload: dict):
        return payload

    body = {
        "item": {
            "name": "password=BodyInlineSecret444 authorization=Bearer BodyBearer555",
            "description": "x",
        },
        "item2": 1,
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/nested", json=body)

    assert response.status_code == 200
    assert response.json() == body
    assert len(request_logs.records) == 1
    filtered = LogContentFilter().filter(request_logs.records[0])
    assert isinstance(filtered, logging.LogRecord)
    rendered = filtered.getMessage()
    assert "BodyInlineSecret444" not in rendered
    assert "BodyBearer555" not in rendered
    assert "'name': 'password=... authorization=...'" in rendered
