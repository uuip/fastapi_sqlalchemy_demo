from unittest.mock import AsyncMock

import pytest

from app.core import db
from app.factory import create_app, wrap_cors


async def test_lifespan_disposes_engine_after_normal_shutdown(monkeypatch):
    engine = AsyncMock()
    monkeypatch.setattr(db, "engine", engine)
    app = create_app(include_admin=False)
    async with app.router.lifespan_context(app):
        engine.dispose.assert_not_awaited()
    engine.dispose.assert_awaited_once_with()


async def test_lifespan_disposes_engine_and_propagates_failure(monkeypatch):
    engine = AsyncMock()
    monkeypatch.setattr(db, "engine", engine)
    app = create_app(include_admin=False)
    with pytest.raises(RuntimeError, match="shutdown failure"):
        async with app.router.lifespan_context(app):
            raise RuntimeError("shutdown failure")
    engine.dispose.assert_awaited_once_with()


async def test_health_endpoint_supports_get_only(client):
    get_rsp = await client.get("/health")
    post_rsp = await client.post("/health")

    assert get_rsp.status_code == 200
    assert get_rsp.json() == {"ok": True}
    assert post_rsp.status_code == 405


async def test_openapi_schema_includes_main_demo_routes(client):
    rsp = await client.get("/openapi.json")

    assert rsp.status_code == 200
    paths = rsp.json()["paths"]
    assert "/health" in paths
    assert "/token" in paths
    assert {path for path in paths if path.startswith("/book")} == {
        "/books",
        "/books/{book_id}",
        "/book/add",
        "/book/update",
        "/book/q",
        "/book/{id}",
    }
    assert not any(path.startswith(("/users", "/account")) for path in paths)
    assert set(rsp.json()["components"]["schemas"]["LoginRequest"]["properties"]) == {"username", "password"}


async def test_create_app_can_disable_openapi_schema(test_settings):
    from httpx import ASGITransport, AsyncClient

    test_settings.openapi_url = None
    test_app = create_app(include_admin=False)

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as c:
        rsp = await c.get("/openapi.json")
        assert (await c.get("/admin/login")).status_code == 404

    assert rsp.status_code == 404


async def test_openapi_documents_login_request(client):
    rsp = await client.get("/openapi.json")

    assert rsp.status_code == 200
    schema = rsp.json()
    token_schema = schema["paths"]["/token"]["post"]["requestBody"]["content"]["application/json"]["schema"]

    assert token_schema["$ref"].endswith("/LoginRequest")


async def test_openapi_matches_book_response_types(client):
    schema = (await client.get("/openapi.json")).json()
    paths = schema["paths"]
    models = schema["components"]["schemas"]
    for path, keys in (("/book/add", {"id"}), ("/book/update", {"id", "operator"})):
        success = paths[path]["post"]["responses"]["200"]["content"]["application/json"]
        wrapper = models[success["schema"]["$ref"].split("/")[-1]]
        data = wrapper["properties"]["data"]["anyOf"][0]
        assert set(models[data["$ref"].split("/")[-1]]["required"]) == keys

    patch = models["BookPatch"]
    assert not patch.get("required")
    for name, expected in (("book_no", "string"), ("title", "string"), ("pages", "integer")):
        assert patch["properties"][name]["type"] == expected
    assert patch["properties"]["pages"]["minimum"] == 0

    book_out = models["BookOut"]
    assert {"id", "book_no", "title", "pages", "created_at", "updated_at"} <= set(book_out["required"])

    books_list_ref = paths["/books"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    books_list_model = models[books_list_ref.split("/")[-1]]
    assert set(books_list_model["properties"]) == {"page", "size", "total", "data"}

    assert "BookCursorPage" not in models
    book_query_ref = paths["/book/q"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    book_query_wrapper = models[book_query_ref.split("/")[-1]]
    assert set(book_query_wrapper["properties"]) == {"code", "msg", "data"}
    book_query_page_ref = book_query_wrapper["properties"]["data"]["anyOf"][0]["$ref"]
    book_query_page = models[book_query_page_ref.split("/")[-1]]
    assert set(book_query_page["properties"]) == {"size", "next_cursor", "has_more", "data"}

    book_id_param = paths["/books/{book_id}"]["get"]["parameters"][0]
    assert book_id_param["name"] == "book_id"
    assert book_id_param["schema"]["exclusiveMinimum"] == 0

    for path, method in (
        ("/books", "post"),
        ("/books/{book_id}", "put"),
        ("/books/{book_id}", "patch"),
        ("/book/add", "post"),
    ):
        assert "409" in paths[path][method]["responses"]
        assert "401" in paths[path][method]["responses"]


async def test_factory_respects_configured_origins_and_openapi_url(test_settings):
    from httpx import ASGITransport, AsyncClient

    test_settings.cors_origins = ["https://allowed.example"]
    test_settings.openapi_url = "/schema"
    app = wrap_cors(create_app(include_admin=False))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        allowed = await client.get("/schema", headers={"Origin": "https://allowed.example"})
        assert "/health" in allowed.json()["paths"]
        assert allowed.headers["access-control-allow-origin"] == "https://allowed.example"
        denied = await client.get("/health", headers={"Origin": "https://other.example"})
        assert "access-control-allow-origin" not in denied.headers
