from datetime import datetime

import pytest
from sqlalchemy import func, select

from app.core.timezone import SHANGHAI_TZ
from app.models import Book
from app.services import book as book_service
from tests.integration.helpers import create_book


@pytest.mark.parametrize("authorization", [None, "Bearer invalid-token"])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_books_resource_requires_authentication_without_changing_data(client, db_session, method, authorization):
    target = await create_book(db_session, book_no="protected-target", title="original-title", pages=10)
    target_id = target.id
    count_before = await db_session.scalar(select(func.count()).select_from(Book))
    path = "/books" if method == "POST" else f"/books/{target_id}"
    headers = {"Authorization": authorization} if authorization else {}
    body = {"book_no": "changed-book", "title": "changed-title", "pages": 20}

    response = await client.request(
        method, path, headers=headers, json=body if method in {"POST", "PUT", "PATCH"} else None
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert await db_session.scalar(select(func.count()).select_from(Book)) == count_before
    assert await db_session.scalar(select(Book.pages).where(Book.id == target_id)) == 10
    stored_title = await db_session.scalar(select(Book.title).where(Book.id == target_id))
    assert stored_title == "original-title"


async def test_public_book_queries_remain_available(client, db_session):
    created = await create_book(db_session, book_no="public-demo", title="title", pages=10)

    detail = await client.get(f"/books/{created.id}")
    assert detail.status_code == 200
    book = detail.json()
    assert book == {
        "id": created.id,
        "book_no": "public-demo",
        "title": "title",
        "pages": 10,
        "created_at": created.created_at.isoformat(),
        "updated_at": created.updated_at.isoformat(),
    }

    listed = await client.get("/books")
    assert listed.status_code == 200
    listed_body = listed.json()
    assert "code" not in listed_body
    assert listed_body["total"] is None
    assert book in listed_body["data"]

    login = await client.post("/token", json={"username": book["book_no"], "password": book["title"]})
    assert login.status_code == 401


async def test_create_defaults_pages_but_replace_requires_it(authorized_client):
    fields = {"book_no": "pages-default", "title": "example"}
    created = await authorized_client.post("/books", json=fields)
    assert created.status_code == 201
    assert created.json()["pages"] == 0

    path = f"/books/{created.json()['id']}"
    replaced = await authorized_client.put(path, json={**fields, "book_no": "should-not-change"})
    assert replaced.status_code == 422
    assert replaced.json()["data"][0]["loc"] == ["body", "pages"]
    assert (await authorized_client.get(path)).json() == created.json()


async def test_books_resource_supports_standard_restful_crud(authorized_client, db_session):
    create_rsp = await authorized_client.post(
        "/books", json={"book_no": "rest-book", "title": "The Odyssey", "pages": 10}
    )

    assert create_rsp.status_code == 201
    created = create_rsp.json()
    assert create_rsp.headers["location"] == f"http://test/books/{created['id']}"
    assert created["id"] > 0
    assert created["book_no"] == "rest-book"
    assert created["pages"] == 10
    assert created["title"] == "The Odyssey"
    assert created["created_at"]
    assert created["updated_at"]

    list_rsp = await authorized_client.get("/books", params={"page": 1, "size": 10})

    assert list_rsp.status_code == 200
    listed = list_rsp.json()
    assert "code" not in listed
    assert listed["page"] == 1
    assert listed["size"] == 10
    assert listed["total"] is None
    assert created in listed["data"]

    detail_rsp = await authorized_client.get(f"/books/{created['id']}")

    assert detail_rsp.status_code == 200
    assert detail_rsp.json() == created

    replace_rsp = await authorized_client.put(
        f"/books/{created['id']}",
        json={"book_no": "rest-book-replaced", "title": "Revised Edition", "pages": 20},
    )

    assert replace_rsp.status_code == 200
    replaced = replace_rsp.json()
    assert replaced["id"] == created["id"]
    assert replaced["book_no"] == "rest-book-replaced"
    assert replaced["title"] == "Revised Edition"
    assert replaced["pages"] == 20
    assert replaced["created_at"] == created["created_at"]
    assert replaced["updated_at"]

    patch_rsp = await authorized_client.patch(f"/books/{created['id']}", json={"pages": 30})

    assert patch_rsp.status_code == 200
    patched = patch_rsp.json()
    assert patched["id"] == created["id"]
    assert patched["book_no"] == "rest-book-replaced"
    assert patched["title"] == "Revised Edition"
    assert patched["pages"] == 30
    assert patched["created_at"] == created["created_at"]
    assert patched["updated_at"]

    stored_title = await db_session.scalar(select(Book.title).where(Book.id == created["id"]))
    assert stored_title == "Revised Edition"

    delete_rsp = await authorized_client.delete(f"/books/{created['id']}")

    assert delete_rsp.status_code == 204
    assert delete_rsp.content == b""
    deleted = await db_session.scalar(select(Book).where(Book.id == created["id"]))
    assert deleted is None


async def test_books_search_matches_literal_wildcards_in_number_and_title(client, db_session):
    by_number = await create_book(db_session, book_no="A50%_OFF")
    by_title = await create_book(db_session, book_no="B", title="Sale 50%_Off today")
    await create_book(db_session, book_no="C", title="50percent_off")
    await create_book(db_session, book_no="D", title="50%Xoff")

    response = await client.get("/books", params={"q": "50%_off"})
    assert response.status_code == 200
    assert response.json()["total"] is None
    assert [book["id"] for book in response.json()["data"]] == [by_number.id, by_title.id]


async def test_books_list_supports_filtering_and_sorting(client, db_session):
    a = await create_book(db_session, book_no="B-001", title="FastAPI Handbook", pages=200)
    b = await create_book(db_session, book_no="B-002", title="SQLAlchemy 2.0", pages=350)
    c = await create_book(db_session, book_no="B-003", title="FastAPI Cookbook", pages=200)

    filtered = await client.get("/books", params={"q": "fastapi", "sort": "-id"})
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()["data"]] == [c.id, a.id]

    by_pages = await client.get("/books", params={"min_pages": 200, "max_pages": 350, "sort": "-pages"})
    assert by_pages.status_code == 200
    assert [item["id"] for item in by_pages.json()["data"]] == [b.id, c.id, a.id]

    exact = await client.get("/books", params={"book_no": "B-002"})
    assert exact.status_code == 200
    assert [item["id"] for item in exact.json()["data"]] == [b.id]

    invalid = await client.get("/books", params={"min_pages": 300, "max_pages": 100})
    assert invalid.status_code == 422


async def test_patch_book_rejects_explicit_null_for_pages(authorized_client, db_session):
    target = await book_service.create_book(db_session, book_no="patch-null-pages", title="Sample book", pages=42)
    await db_session.commit()

    rsp = await authorized_client.patch(f"/books/{target.id}", json={"pages": None})

    assert rsp.status_code == 422
    body = rsp.json()
    assert body["code"] == 422
    assert any(issue["loc"] == ["body", "pages"] for issue in body["data"])


async def test_patch_book_rejects_explicit_null_for_book_no(authorized_client, db_session):
    target = await book_service.create_book(db_session, book_no="patch-null-book_no", title="Sample book", pages=10)
    await db_session.commit()

    rsp = await authorized_client.patch(f"/books/{target.id}", json={"book_no": None})

    assert rsp.status_code == 422
    body = rsp.json()
    assert any(issue["loc"] == ["body", "book_no"] for issue in body["data"])


async def test_books_resource_returns_404_for_missing_book(client):
    rsp = await client.get("/books/999999")

    assert rsp.status_code == 404
    assert rsp.json() == {"code": 404, "msg": "Book not found", "data": None}


@pytest.mark.parametrize("bad_id", [0, -1])
async def test_books_resource_rejects_non_positive_book_id(authorized_client, bad_id):
    for method, payload in [
        ("GET", None),
        ("PUT", {"book_no": "B", "title": "T", "pages": 1}),
        ("PATCH", {"pages": 1}),
        ("DELETE", None),
    ]:
        rsp = await authorized_client.request(method, f"/books/{bad_id}", json=payload)
        assert rsp.status_code == 422
        assert any(issue["loc"] == ["path", "book_id"] for issue in rsp.json()["data"])


async def test_create_book_delegates_to_book_service_create_entrypoint(
    authorized_client, monkeypatch: pytest.MonkeyPatch
):
    calls = {}
    ts = datetime(2026, 1, 1, 8, 0, 0, tzinfo=SHANGHAI_TZ)

    class CreatedBook:
        id = 123
        book_no = "delegated-book"
        title = "The Odyssey"
        pages = 42
        created_at = ts
        updated_at = ts

    async def fake_create_book(session, *, book_no: str, title: str, pages: int):
        calls["session"] = session
        calls["book_no"] = book_no
        calls["title"] = title
        calls["pages"] = pages
        return CreatedBook()

    monkeypatch.setattr(book_service, "create_book", fake_create_book)

    rsp = await authorized_client.post(
        "/books", json={"book_no": "delegated-book", "title": "The Odyssey", "pages": 42}
    )

    assert rsp.status_code == 201
    assert rsp.headers["location"] == "http://test/books/123"
    assert rsp.json() == {
        "id": 123,
        "book_no": "delegated-book",
        "title": "The Odyssey",
        "pages": 42,
        "created_at": "2026-01-01T08:00:00+08:00",
        "updated_at": "2026-01-01T08:00:00+08:00",
    }
    assert calls["book_no"] == "delegated-book"
    assert calls["title"] == "The Odyssey"
    assert calls["pages"] == 42


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH"])
async def test_duplicate_book_no_is_a_conflict(authorized_client, db_session, method):
    await create_book(db_session, book_no="existing")
    target = await create_book(db_session, book_no="unchanged", pages=12)
    url = "/books" if method == "POST" else f"/books/{target.id}"
    response = await authorized_client.request(method, url, json={"book_no": "existing", "title": "other", "pages": 15})

    assert response.status_code == 409
    assert response.json() == {"code": 409, "msg": "Book number already exists", "data": None}
    rows = await db_session.execute(select(Book.book_no, Book.pages).order_by(Book.id))
    assert rows.all() == [("existing", 100), ("unchanged", 12)]


@pytest.mark.parametrize("value", ["abc", 1.5])
async def test_non_integer_values_rejected_before_database_writes(authorized_client, db_session, value):
    target = await create_book(db_session, book_no="original", pages=12)
    target_id = target.id
    body = {"book_no": "outside", "title": "test", "pages": value}
    for method, url, payload in [
        ("POST", "/books", body),
        ("PUT", f"/books/{target_id}", body),
        ("PATCH", f"/books/{target_id}", {"pages": value}),
        ("POST", "/book/update", {"id": target_id, "pages": value}),
        ("POST", "/book/update", {"id": value, "pages": 5}),
        ("GET", f"/books/{value}", None),
        ("GET", f"/book/{value}", None),
        ("GET", f"/book/q?pages={value}", None),
        ("GET", f"/book/q?pages=1&cursor={value}", None),
    ]:
        response = await authorized_client.request(method, url, json=payload)
        assert response.status_code == 422, (url, response.text)
        assert response.json()["code"] == 422

    assert await db_session.scalar(select(Book.pages).where(Book.id == target_id)) == 12
    assert await db_session.scalar(select(Book.id).where(Book.book_no == "outside")) is None
