from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import db
from app.core.password import verify_password
from app.main import app
from app.models import User
from tests.integration.helpers import login


async def test_writes_are_visible_outside_the_request(async_engine, monkeypatch):
    # Keep the actual session dependency and route commits, without the rollback fixture.
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    monkeypatch.setattr(db, "session_factory", factory)
    ids = []

    async def read_user(user_id):
        async with async_engine.connect() as connection:
            row = await connection.execute(select(User.__table__).where(User.id == user_id))
            return row.one_or_none()

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/users", json={"username": "committed", "password": "password"})
            assert response.status_code == 201
            operator = response.json()["id"]
            ids.append(operator)
            stored = await read_user(operator)
            assert stored is not None
            assert stored.username == "committed"
            assert await verify_password("password", stored.password)

            token = await login(client, username="committed")
            client.headers["Authorization"] = f"Bearer {token}"
            response = await client.post("/account/add")
            assert response.status_code == 200
            target = response.json()["data"]["id"]
            ids.append(target)
            stored = await read_user(target)
            assert stored is not None
            assert stored.energy == 333

            path = f"/users/{target}"
            body = {"username": "replaced", "password": "updated", "energy": 20}
            assert (await client.put(path, json=body)).status_code == 200
            replaced = await read_user(target)
            assert (replaced.username, replaced.energy) == ("replaced", 20)
            assert await verify_password("updated", replaced.password)

            assert (await client.patch(path, json={"energy": 25})).status_code == 200
            assert (await read_user(target)).energy == 25

            response = await client.post("/account/update", json={"id": target, "energy": 30})
            assert response.status_code == 200
            assert (await read_user(target)).energy == 30

            response = await client.patch(path, json={"username": "committed", "energy": 99})
            assert response.status_code == 409
            unchanged = await read_user(target)
            assert (unchanged.username, unchanged.energy) == ("replaced", 30)

            assert (await client.delete(path)).status_code == 204
            assert await read_user(target) is None
    finally:
        async with async_engine.begin() as connection:
            await connection.execute(delete(User).where(User.id.in_(ids)))
