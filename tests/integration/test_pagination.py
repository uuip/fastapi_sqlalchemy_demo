from sqlalchemy import event, select

from app.models import User
from app.schemas.pagination import CursorPage, CursorPagination, OffsetPage, OffsetPagination
from app.schemas.user import UserOut
from tests.integration.helpers import create_user


async def test_offset_page_create_preserves_filters_and_query_order(db_session):
    first = await create_user(db_session, username="first", energy=10)
    await create_user(db_session, username="excluded", energy=1)
    await create_user(db_session, username="last", energy=20)
    query = select(User).where(User.energy >= 10).order_by(User.id.desc())

    page = await OffsetPage[UserOut].create(db_session, query, OffsetPagination(page=2, size=1))
    assert page.model_dump() == {
        "code": 200,
        "page": 2,
        "size": 1,
        "total": None,
        "data": [{"id": first.id, "username": "first", "energy": 10}],
    }

    empty = await OffsetPage[UserOut].create(db_session, query, OffsetPagination(page=3, size=1))
    assert empty.total is None
    assert empty.data == []


async def test_cursor_page_create_uses_the_supplied_column_and_accepts_zero(db_session):
    high = await create_user(db_session, username="high", energy=10)
    zero = await create_user(db_session, username="zero", energy=0)
    low = await create_user(db_session, username="low", energy=-10)
    query = select(User)

    first = await CursorPage[UserOut].create(db_session, query, CursorPagination(size=2), cursor_column=User.energy)
    assert [item.id for item in first.data] == [low.id, zero.id]
    assert first.has_more is True
    assert first.next_cursor == 0

    last = await CursorPage[UserOut].create(
        db_session, query, CursorPagination(cursor=first.next_cursor, size=1), cursor_column=User.energy
    )
    assert [item.id for item in last.data] == [high.id]
    assert last.has_more is False
    assert last.next_cursor is None


async def test_cursor_page_paginates_a_single_column_in_cursor_order(db_session):
    first = await create_user(db_session, username="first")
    second = await create_user(db_session, username="second")
    query = select(User.id).order_by(User.id.desc())

    page = await CursorPage[int].create(db_session, query, CursorPagination(size=1), cursor_column=User.id)
    assert page.data == [first.id]
    assert page.has_more is True
    assert page.next_cursor == first.id

    last = await CursorPage[int].create(
        db_session, query, CursorPagination(cursor=page.next_cursor, size=1), cursor_column=User.id
    )
    assert last.data == [second.id]
    assert last.has_more is False
    assert last.next_cursor is None


async def test_users_second_page_skips_count(client, db_session):
    await create_user(db_session, username="first")
    second = await create_user(db_session, username="second", energy=20)
    statements = []
    connection = db_session.get_bind()

    def record_select(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().lower().startswith("select"):
            statements.append(statement.lower())

    event.listen(connection, "before_cursor_execute", record_select)
    try:
        response = await client.get("/users", params={"page": 2, "size": 1})
    finally:
        event.remove(connection, "before_cursor_execute", record_select)

    assert response.status_code == 200
    assert len(statements) == 1
    assert "count(" not in statements[0]
    assert response.json() == {
        "code": 200,
        "page": 2,
        "size": 1,
        "total": None,
        "data": [{"id": second.id, "username": "second", "energy": 20}],
    }


async def test_users_empty_page(client):
    response = await client.get("/users")
    assert response.status_code == 200
    assert response.json() == {"code": 200, "page": 1, "size": 10, "total": None, "data": []}


async def test_cursor_pagination_uses_default_size_and_reports_no_more(client, db_session):
    first = await create_user(db_session, username="first", energy=100)
    second = await create_user(db_session, username="second", energy=100)

    response = await client.get("/account/q", params={"energy": 100})

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    assert body["size"] == 10
    assert body["has_more"] is False
    assert body["next_cursor"] is None
    assert [item["id"] for item in body["data"]] == [first.id, second.id]


async def test_cursor_pagination_filters_after_cursor_and_reports_next_cursor(client, db_session):
    first = await create_user(db_session, username="first", energy=100)
    second = await create_user(db_session, username="second", energy=100)
    third = await create_user(db_session, username="third", energy=100)

    response = await client.get("/account/q", params={"energy": 100, "cursor": first.id, "size": 1})

    assert response.status_code == 200
    body = response.json()
    assert body["size"] == 1
    assert body["has_more"] is True
    assert body["next_cursor"] == second.id
    assert [item["id"] for item in body["data"]] == [second.id]
    assert third.id > second.id


async def test_cursor_pagination_rejects_zero_size(client):
    response = await client.get("/account/q", params={"energy": 100, "size": 0})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "size"]


async def test_cursor_pagination_rejects_non_integer_cursor(client):
    response = await client.get("/account/q", params={"energy": 100, "cursor": "abc"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 422
    assert body["msg"] == "Request validation error"
    assert body["data"][0]["loc"] == ["query", "cursor"]


async def test_both_page_sizes_are_bounded(client):
    for path in ("/account/q?energy=1&", "/users?"):
        assert (await client.get(path + "size=200")).status_code == 200
        response = await client.get(path + "size=201")
        assert response.status_code == 422
        assert response.json()["data"][0]["loc"] == ["query", "size"]


async def test_offset_pagination_rejects_zero_page(client):
    response = await client.get("/users", params={"page": 0})
    assert response.status_code == 422
    assert response.json()["data"][0]["loc"] == ["query", "page"]
