from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.factory import create_app, wrap_cors
from app.models import Book, User
from tests.integration.helpers import create_user, login


async def test_writes_are_visible_outside_the_request(async_engine):
    # Keep the actual session dependency and route commits, without the rollback fixture.
    ids = []

    async def read_book(book_id):
        async with async_engine.connect() as connection:
            row = await connection.execute(select(Book.__table__).where(Book.id == book_id))
            return row.one_or_none()

    async with AsyncSession(async_engine, expire_on_commit=False) as session:
        operator = await create_user(session, username="operator")

    try:
        async with AsyncClient(
            transport=ASGITransport(app=wrap_cors(create_app(include_admin=False))), base_url="http://test"
        ) as client:
            token = await login(client, username=operator.username)
            client.headers["Authorization"] = f"Bearer {token}"

            response = await client.post("/books", json={"book_no": "committed", "title": "First Edition"})
            assert response.status_code == 201
            first = response.json()["id"]
            ids.append(first)
            stored = await read_book(first)
            assert stored is not None
            assert (stored.book_no, stored.title) == ("committed", "First Edition")

            response = await client.post(
                "/book/add", json={"book_no": "wrapped-committed", "title": "Sample book", "pages": 333}
            )
            assert response.status_code == 200
            target = response.json()["data"]["id"]
            ids.append(target)
            stored = await read_book(target)
            assert stored is not None
            assert stored.pages == 333

            path = f"/books/{target}"
            body = {"book_no": "replaced", "title": "updated", "pages": 20}
            assert (await client.put(path, json=body)).status_code == 200
            replaced = await read_book(target)
            assert (replaced.book_no, replaced.pages) == ("replaced", 20)
            assert replaced.title == "updated"

            assert (await client.patch(path, json={"pages": 25})).status_code == 200
            assert (await read_book(target)).pages == 25

            response = await client.post("/book/update", json={"id": target, "pages": 30})
            assert response.status_code == 200
            assert response.json()["data"] == {"id": target, "operator": operator.username}
            assert (await read_book(target)).pages == 30

            response = await client.patch(path, json={"book_no": "committed", "pages": 99})
            assert response.status_code == 409
            unchanged = await read_book(target)
            assert (unchanged.book_no, unchanged.pages) == ("replaced", 30)

            assert (await client.delete(path)).status_code == 204
            assert await read_book(target) is None
            assert await login(client, username=operator.username)
            async with async_engine.connect() as connection:
                assert (await connection.scalars(select(User.username))).all() == [operator.username]
    finally:
        async with async_engine.begin() as connection:
            await connection.execute(delete(Book).where(Book.id.in_(ids)))
            await connection.execute(delete(User).where(User.id == operator.id))
