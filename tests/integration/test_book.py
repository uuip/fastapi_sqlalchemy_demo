from datetime import UTC, datetime

from sqlalchemy import func, select

from app.models import Book
from tests.integration.helpers import create_book, create_user, login


async def test_add_book_requires_auth(client, db_session):
    unauth = await client.post("/book/add", json={"book_no": "unauth", "title": "No Auth", "pages": 10})
    assert unauth.status_code == 401
    assert unauth.json() == {"code": 401, "msg": "Not authenticated", "data": None}
    assert await db_session.scalar(select(Book.id).where(Book.book_no == "unauth")) is None


async def test_add_book_creates_book(authorized_client, db_session):
    rsp = await authorized_client.post("/book/add", json={"book_no": "wrapped-book", "title": "Wrapped", "pages": 333})
    assert rsp.status_code == 200
    data = rsp.json()
    assert "id" in data["data"]
    book = await db_session.scalar(select(Book).where(Book.id == data["data"]["id"]))
    assert book is not None
    assert book.book_no == "wrapped-book"
    assert book.title == "Wrapped"
    assert book.pages == 333


async def test_database_overflow_rolls_back_the_book_update(authorized_client, db_session):
    maximum = 2**63 - 1
    created = await authorized_client.post("/books", json={"book_no": "limit", "title": "Limit", "pages": maximum})
    assert created.status_code == 201
    book_id = created.json()["id"]
    rejected = await authorized_client.patch(f"/books/{book_id}", json={"title": "Changed", "pages": maximum + 1})
    assert rejected.status_code == 500
    assert rejected.json() == {"code": 500, "msg": "Database operation failed", "data": None}
    row = await db_session.execute(select(Book.title, Book.pages).where(Book.id == book_id))
    assert row.one() == ("Limit", maximum)


async def test_get_book_returns_serialized_book(client, db_session):
    book = await create_book(db_session, book_no="detail-book", pages=123)

    rsp = await client.get(f"/book/{book.id}")

    assert rsp.status_code == 200
    body = rsp.json()
    assert body["code"] == 200
    assert body["msg"] == "success"
    assert body["data"]["id"] == book.id
    assert body["data"]["book_no"] == "detail-book"
    assert body["data"]["pages"] == 123
    assert body["data"]["title"] == "Sample book"
    assert body["data"]["created_year"] >= 2024


async def test_get_book_returns_404_for_missing_book(client):
    rsp = await client.get("/book/999999")

    assert rsp.status_code == 404
    assert rsp.json() == {"code": 404, "msg": "Book not found", "data": None}


async def test_query_books_filters_by_pages_and_cursor_paginates(client, db_session):
    await create_book(db_session, book_no="too-low", pages=100)
    first = await create_book(db_session, book_no="first-match", pages=250)
    second = await create_book(db_session, book_no="second-match", pages=300)
    third = await create_book(db_session, book_no="third-match", pages=350)

    first_page = await client.get("/book/q", params={"pages": 200, "size": 2})

    assert first_page.status_code == 200
    first_body = first_page.json()
    assert first_body["code"] == 200
    assert first_body["msg"] == "success"
    first_data = first_body["data"]
    assert first_data["size"] == 2
    assert first_data["has_more"] is True
    assert first_data["next_cursor"] == second.id
    assert [item["id"] for item in first_data["data"]] == [first.id, second.id]

    second_page = await client.get(
        "/book/q",
        params={"pages": 200, "size": 2, "cursor": first_data["next_cursor"]},
    )

    assert second_page.status_code == 200
    second_data = second_page.json()["data"]
    assert second_data["has_more"] is False
    assert second_data["next_cursor"] is None
    assert [item["id"] for item in second_data["data"]] == [third.id]


async def test_query_books_includes_zero_page_books(client, db_session):
    zero_page = await create_book(db_session, book_no="zero-pages", pages=0)

    rsp = await client.get("/book/q", params={"pages": 0})

    assert rsp.status_code == 200
    assert [item["id"] for item in rsp.json()["data"]["data"]] == [zero_page.id]


async def test_query_books_rejects_negative_pages(client):
    rsp = await client.get("/book/q", params={"pages": -1})

    assert rsp.status_code == 422
    body = rsp.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "pages"]


async def test_update_book_requires_bearer_token(client, db_session):
    target = await create_book(db_session, book_no="target", pages=50)

    rsp = await client.post("/book/update", json={"id": target.id, "pages": 80})

    assert rsp.status_code == 401
    assert rsp.json() == {"code": 401, "msg": "Not authenticated", "data": None}


async def test_update_book_rejects_invalid_bearer_token(client, db_session):
    target = await create_book(db_session, book_no="target", pages=50)

    rsp = await client.post(
        "/book/update",
        json={"id": target.id, "pages": 80},
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert rsp.status_code == 401
    assert rsp.json() == {"code": 401, "msg": "Could not validate credentials", "data": None}


async def test_update_book_changes_pages_when_authenticated(client, db_session):
    operator = await create_user(db_session, username="operator")
    target = await create_book(db_session, book_no="target", pages=50)
    token = await login(client, username=operator.username)

    rsp = await client.post(
        "/book/update",
        json={"id": target.id, "pages": 80},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert rsp.status_code == 200
    body = rsp.json()
    assert body["data"] == {"id": target.id, "operator": "operator"}
    await db_session.refresh(target)
    assert target.pages == 80
    assert await db_session.scalar(select(Book.pages).where(Book.id == target.id)) == 80


async def test_update_book_returns_404_when_authenticated_book_is_missing(client, db_session):
    operator = await create_user(db_session, username="operator")
    token = await login(client, username=operator.username)

    rsp = await client.post(
        "/book/update",
        json={"id": 999999, "pages": 80},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert rsp.status_code == 404
    assert rsp.json() == {"code": 404, "msg": "Book not found", "data": None}


async def test_no_leftover_data(db_session):
    st = select(func.count("*")).select_from(Book)
    rst = await db_session.scalar(st)
    assert rst == 0


async def test_log_request_records_successful_business_query(client, db_session, request_logs):
    await create_book(db_session, book_no="below-threshold", pages=100)
    matched = await create_book(db_session, book_no="matched", pages=200)

    response = await client.get("/book/q", params={"pages": 150, "size": 1})

    assert response.status_code == 200
    assert response.json()["data"]["data"][0]["id"] == matched.id
    assert request_logs.messages == ["GET /book/q query: {'pages': '150', 'size': '1'}"]


async def test_book_timestamps_match_between_detail_and_cursor(db_session, client):
    book = await create_book(db_session, book_no="cross-year", pages=10)
    book.created_at = datetime.fromisoformat("2025-12-31T11:30:00-05:00")
    book.updated_at = datetime(2025, 12, 31, 17, 45, tzinfo=UTC)
    await db_session.commit()

    detail = await client.get(f"/book/{book.id}")
    page = await client.get("/book/q", params={"pages": 1})
    assert detail.status_code == page.status_code == 200
    data = detail.json()["data"]
    assert page.json()["data"]["data"] == [data]
    assert data["created_at"] == "2026-01-01T00:30:00+08:00"
    assert data["updated_at"] == "2026-01-01T01:45:00+08:00"
    assert data["created_year"] == 2026
