from sqlalchemy import event, insert, select

from app.core.pagination import cursor_page, offset_page
from app.models import Book
from app.schemas.book import BookOut
from app.schemas.pagination import CursorPagination, OffsetPage, OffsetPagination
from tests.integration.helpers import create_book


async def test_offset_page_create_preserves_filters_and_query_order(db_session):
    first = await create_book(db_session, book_no="first", pages=10)
    await create_book(db_session, book_no="excluded", pages=1)
    await create_book(db_session, book_no="last", pages=20)
    query = select(Book).where(Book.pages >= 10).order_by(Book.id.desc())

    page = await offset_page(db_session, query, OffsetPagination(page=2, size=1))
    assert OffsetPage[BookOut].model_validate(page, from_attributes=True).model_dump() == {
        "page": 2,
        "size": 1,
        "total": None,
        "data": [
            {
                "id": first.id,
                "book_no": "first",
                "title": "Sample book",
                "pages": 10,
                "created_at": first.created_at,
                "updated_at": first.updated_at,
            }
        ],
    }

    empty = await offset_page(db_session, query, OffsetPagination(page=3, size=1))
    assert empty.total is None
    assert empty.data == []


async def test_cursor_page_create_uses_the_supplied_unique_column_and_accepts_zero(db_session):
    await db_session.execute(
        insert(Book),
        [
            {"id": -1, "book_no": "neg-id", "title": "Neg", "pages": 10},
            {"id": 0, "book_no": "zero-id", "title": "Zero", "pages": 10},
            {"id": 1, "book_no": "pos-id", "title": "Pos", "pages": 10},
        ],
    )
    await db_session.flush()
    query = select(Book)

    first = await cursor_page(db_session, query, CursorPagination(size=2), cursor_column=Book.id)
    assert [item.id for item in first.data] == [-1, 0]
    assert first.has_more is True
    assert first.next_cursor == 0

    last = await cursor_page(
        db_session, query, CursorPagination(cursor=first.next_cursor, size=1), cursor_column=Book.id
    )
    assert [item.id for item in last.data] == [1]
    assert last.has_more is False
    assert last.next_cursor is None


async def test_cursor_page_paginates_a_single_column_in_cursor_order(db_session):
    first = await create_book(db_session, book_no="first")
    second = await create_book(db_session, book_no="second")
    query = select(Book.id).order_by(Book.id.desc())

    page = await cursor_page(db_session, query, CursorPagination(size=1), cursor_column=Book.id)
    assert page.data == [first.id]
    assert page.has_more is True
    assert page.next_cursor == first.id

    last = await cursor_page(
        db_session, query, CursorPagination(cursor=page.next_cursor, size=1), cursor_column=Book.id
    )
    assert last.data == [second.id]
    assert last.has_more is False
    assert last.next_cursor is None


async def test_paginate_selected_columns(db_session):
    first = await create_book(db_session, book_no="first")
    second = await create_book(db_session, book_no="second")
    query = select(Book.id, Book.book_no).order_by(Book.id.desc())

    cursor = await cursor_page(db_session, query, CursorPagination(size=1), cursor_column=Book.id)
    assert cursor.data == [(first.id, "first")]
    assert cursor.next_cursor == first.id
    offset = await offset_page(db_session, query, OffsetPagination(size=1))
    assert offset.data == [(second.id, "second")]


async def test_books_second_page_skips_count(client, db_session):
    await create_book(db_session, book_no="first")
    second = await create_book(db_session, book_no="second", pages=20)
    statements = []
    connection = db_session.get_bind()

    def record_select(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().lower().startswith("select"):
            statements.append(statement.lower())

    event.listen(connection, "before_cursor_execute", record_select)
    try:
        response = await client.get("/books", params={"page": 2, "size": 1})
    finally:
        event.remove(connection, "before_cursor_execute", record_select)

    assert response.status_code == 200
    assert len(statements) == 1
    assert "count(" not in statements[0]
    assert response.json() == {
        "page": 2,
        "size": 1,
        "total": None,
        "data": [
            {
                "id": second.id,
                "book_no": "second",
                "title": "Sample book",
                "pages": 20,
                "created_at": second.created_at.isoformat(),
                "updated_at": second.updated_at.isoformat(),
            }
        ],
    }


async def test_books_empty_page(client):
    response = await client.get("/books")
    assert response.status_code == 200
    assert response.json() == {"page": 1, "size": 10, "total": None, "data": []}


async def test_cursor_pagination_uses_default_size_and_reports_no_more(client, db_session):
    first = await create_book(db_session, book_no="first", pages=100)
    second = await create_book(db_session, book_no="second", pages=100)

    response = await client.get("/book/q", params={"pages": 100})

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    assert body["msg"] == "success"
    page = body["data"]
    assert page["size"] == 10
    assert page["has_more"] is False
    assert page["next_cursor"] is None
    assert [item["id"] for item in page["data"]] == [first.id, second.id]


async def test_cursor_pagination_filters_after_cursor_and_reports_next_cursor(client, db_session):
    first = await create_book(db_session, book_no="first", pages=100)
    second = await create_book(db_session, book_no="second", pages=100)
    third = await create_book(db_session, book_no="third", pages=100)

    response = await client.get("/book/q", params={"pages": 100, "cursor": first.id, "size": 1})

    assert response.status_code == 200
    page = response.json()["data"]
    assert page["size"] == 1
    assert page["has_more"] is True
    assert page["next_cursor"] == second.id
    assert [item["id"] for item in page["data"]] == [second.id]
    assert third.id > second.id


async def test_cursor_pagination_rejects_zero_size(client):
    response = await client.get("/book/q", params={"pages": 100, "size": 0})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "size"]


async def test_cursor_pagination_rejects_non_integer_cursor(client):
    response = await client.get("/book/q", params={"pages": 100, "cursor": "abc"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "cursor"]


async def test_both_page_sizes_are_bounded(client):
    for path in ("/book/q?pages=1&", "/books?"):
        assert (await client.get(path + "size=200")).status_code == 200
        response = await client.get(path + "size=201")
        assert response.status_code == 422
        assert response.json()["data"][0]["loc"] == ["query", "size"]


async def test_offset_pagination_rejects_zero_page(client):
    response = await client.get("/books", params={"page": 0})
    assert response.status_code == 422
    assert response.json()["data"][0]["loc"] == ["query", "page"]


async def test_offset_overflow_returns_database_error(client):
    page = 2**62 + 1
    valid = await client.get("/books", params={"page": page, "size": 1})
    assert valid.status_code == 200
    assert valid.json() == {"page": page, "size": 1, "total": None, "data": []}

    overflow = await client.get("/books", params={"page": page, "size": 2})
    assert overflow.status_code == 500
    assert overflow.json() == {"code": 500, "msg": "Database operation failed", "data": None}
