from dataclasses import dataclass
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.db import async_session
from app.core.exceptions import ApiException
from app.core.timezone import SHANGHAI_TZ
from app.deps import authenticate
from app.factory import create_app, wrap_cors
from app.schemas.pagination import OffsetPage
from app.services import book as book_service


@dataclass
class FakeBook:
    id: int
    book_no: str
    title: str
    pages: int
    created_at: datetime = datetime(2026, 1, 1, 8, 0, 0, tzinfo=SHANGHAI_TZ)
    updated_at: datetime = datetime(2026, 1, 1, 9, 0, 0, tzinfo=SHANGHAI_TZ)


class DummySession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def rest_env():
    session = DummySession()
    fastapi_app = create_app(include_admin=False)

    async def override_session():
        yield session

    fastapi_app.dependency_overrides[async_session] = override_session
    return wrap_cors(fastapi_app), fastapi_app, session


def _authorize(fastapi_app) -> None:
    async def override_auth():
        return object()

    fastapi_app.dependency_overrides[authenticate] = override_auth


async def test_list_books_returns_pure_offset_page_with_filters(rest_env, monkeypatch):
    asgi_app, _, _ = rest_env
    captured = {}
    sample = FakeBook(id=7, book_no="B007", title="Clean REST", pages=120)

    async def fake_list_books(session, *, pagination, filters):
        captured["pagination"] = pagination
        captured["filters"] = filters
        return OffsetPage(page=pagination.page, size=pagination.size, total=None, data=[sample])

    monkeypatch.setattr(book_service, "list_books", fake_list_books)

    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        rsp = await client.get(
            "/books",
            params={"page": 2, "size": 5, "q": "  Clean  ", "min_pages": 10, "max_pages": 200, "sort": "-pages"},
        )

    assert rsp.status_code == 200
    body = rsp.json()
    assert "code" not in body
    assert body == {
        "page": 2,
        "size": 5,
        "total": None,
        "data": [
            {
                "id": 7,
                "book_no": "B007",
                "title": "Clean REST",
                "pages": 120,
                "created_at": "2026-01-01T08:00:00+08:00",
                "updated_at": "2026-01-01T09:00:00+08:00",
            }
        ],
    }
    assert (captured["pagination"].page, captured["pagination"].size) == (2, 5)
    assert captured["filters"].q == "Clean"
    assert (captured["filters"].min_pages, captured["filters"].max_pages, captured["filters"].sort) == (
        10,
        200,
        "-pages",
    )


@pytest.mark.parametrize(
    "params",
    [
        {"min_pages": 50, "max_pages": 10},
        {"min_pages": -1},
        {"max_pages": -1},
        {"q": "   "},
        {"book_no": "   "},
        {"sort": "unknown"},
    ],
)
async def test_list_books_rejects_invalid_filter_params(rest_env, params):
    asgi_app, _, _ = rest_env
    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        rsp = await client.get("/books", params=params)

    assert rsp.status_code == 422
    assert rsp.json()["code"] == 422


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_all_write_endpoints_require_authentication(rest_env, method):
    asgi_app, _, _ = rest_env
    url = "/books" if method == "POST" else "/books/1"
    body = {"book_no": "B001", "title": "Title", "pages": 10} if method != "DELETE" else None
    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        rsp = await client.request(method, url, json=body)

    assert rsp.status_code == 401
    assert rsp.headers["www-authenticate"] == "Bearer"
    assert rsp.json() == {"code": 401, "msg": "Not authenticated", "data": None}


async def test_create_book_sets_location_header_and_strips_inputs(rest_env, monkeypatch):
    asgi_app, fastapi_app, session = rest_env
    _authorize(fastapi_app)
    captured = {}

    async def fake_create_book(s, *, book_no, title, pages):
        captured.update(book_no=book_no, title=title, pages=pages)
        return FakeBook(id=42, book_no=book_no, title=title, pages=pages)

    monkeypatch.setattr(book_service, "create_book", fake_create_book)

    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        rsp = await client.post("/books", json={"book_no": "  B042  ", "title": "  REST Guide  "})

    assert rsp.status_code == 201
    assert rsp.headers["location"] == "http://test/books/42"
    assert rsp.json() == {
        "id": 42,
        "book_no": "B042",
        "title": "REST Guide",
        "pages": 0,
        "created_at": "2026-01-01T08:00:00+08:00",
        "updated_at": "2026-01-01T09:00:00+08:00",
    }
    assert captured == {"book_no": "B042", "title": "REST Guide", "pages": 0}
    assert session.commits == 1


@pytest.mark.parametrize("bad_id", [0, -1])
@pytest.mark.parametrize("method", ["GET", "PUT", "PATCH", "DELETE"])
async def test_invalid_book_id_returns_422(rest_env, method, bad_id):
    asgi_app, fastapi_app, _ = rest_env
    _authorize(fastapi_app)
    body = {"book_no": "B001", "title": "Title", "pages": 10} if method in {"PUT", "PATCH"} else None

    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        rsp = await client.request(method, f"/books/{bad_id}", json=body)

    assert rsp.status_code == 422
    assert rsp.json()["code"] == 422
    assert any(issue["loc"] == ["path", "book_id"] for issue in rsp.json()["data"])


async def test_wrapped_book_routes_enforce_auth_and_bounds(rest_env):
    asgi_app, fastapi_app, _ = rest_env

    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        unauth_add = await client.post("/book/add", json={"book_no": "B1", "title": "T", "pages": 1})
        assert unauth_add.status_code == 401

        _authorize(fastapi_app)
        for method, url, body in [
            ("GET", "/book/0", None),
            ("GET", "/book/-1", None),
            ("GET", "/book/q?pages=-1", None),
            ("GET", "/book/q?pages=0&cursor=-1", None),
            ("POST", "/book/update", {"id": 0, "pages": 10}),
            ("POST", "/book/update", {"id": 1, "pages": -1}),
            ("POST", "/book/add", {"book_no": "B1", "title": "T", "pages": -1}),
        ]:
            rsp = await client.request(method, url, json=body)
            assert rsp.status_code == 422, (method, url, body, rsp.text)


async def test_api_exceptions_map_to_envelope_responses(rest_env, monkeypatch):
    asgi_app, fastapi_app, session = rest_env
    _authorize(fastapi_app)

    async def raise_not_found(s, *, book_id):
        raise ApiException("Book not found", status_code=404)

    async def raise_conflict(s, *, book_no, title, pages):
        raise ApiException("Book number already exists", status_code=409)

    monkeypatch.setattr(book_service, "get_book", raise_not_found)
    monkeypatch.setattr(book_service, "create_book", raise_conflict)

    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        missing = await client.get("/books/99")
        conflict = await client.post("/books", json={"book_no": "dup", "title": "Dup", "pages": 1})

    assert missing.status_code == 404
    assert missing.json() == {"code": 404, "msg": "Book not found", "data": None}
    assert conflict.status_code == 409
    assert conflict.json() == {"code": 409, "msg": "Book number already exists", "data": None}
    assert session.commits == 0


async def test_put_patch_and_delete_book_happy_paths(rest_env, monkeypatch):
    asgi_app, fastapi_app, session = rest_env
    _authorize(fastapi_app)
    patch_calls = {}

    async def fake_update(s, *, book_id, fields):
        patch_calls["fields"] = dict(fields)
        return FakeBook(
            id=book_id,
            book_no=fields.get("book_no", "B001"),
            title=fields.get("title", "Original"),
            pages=fields.get("pages", 10),
        )

    async def fake_delete(s, *, book_id):
        return None

    monkeypatch.setattr(book_service, "update_book", fake_update)
    monkeypatch.setattr(book_service, "delete_book", fake_delete)

    async with AsyncClient(transport=ASGITransport(app=asgi_app), base_url="http://test") as client:
        put_rsp = await client.put("/books/5", json={"book_no": "B005", "title": "Replaced", "pages": 20})
        patch_rsp = await client.patch("/books/5", json={"pages": 30})
        delete_rsp = await client.delete("/books/5")

    assert put_rsp.status_code == 200
    assert put_rsp.json()["title"] == "Replaced"
    assert patch_rsp.status_code == 200
    assert patch_calls["fields"] == {"pages": 30}
    assert delete_rsp.status_code == 204
    assert delete_rsp.content == b""
    assert session.commits == 3
