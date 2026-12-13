import pytest
from sqlalchemy import select
from starlette.requests import Request

from app.core import db
from app.core.password import verify_password
from app.models import User
from tests.integration.helpers import create_user


@pytest.fixture(autouse=True)
def admin_session(admin_views, db_session, monkeypatch):
    monkeypatch.setattr(admin_views.UserAdmin, "session_maker", db.session_factory)


async def test_admin_preserves_and_replaces_password_hashes(db_session, admin_views):
    view = admin_views.UserAdmin()
    request = Request({"type": "http", "method": "POST", "path": "/admin/user/create", "session": {}})

    created = await view.insert_model(request, {"username": "admin-created", "password": "old-pw", "energy": 10})
    original_hash = await db_session.scalar(select(User.password).where(User.id == created.id))
    assert await verify_password("old-pw", original_hash)

    await view.update_model(request, str(created.id), {"password": original_hash, "energy": 20})
    unchanged_hash = await db_session.scalar(select(User.password).where(User.id == created.id))
    assert unchanged_hash == original_hash
    assert await verify_password("old-pw", unchanged_hash)

    await view.update_model(request, str(created.id), {"password": "new-pw", "energy": 30})
    updated_hash = await db_session.scalar(select(User.password).where(User.id == created.id))
    assert await verify_password("new-pw", updated_hash)
    assert not await verify_password("old-pw", updated_hash)


async def test_admin_form_edits_user_without_overwriting_timestamps_or_password(client, db_session):
    await create_user(db_session, username="admin-operator")
    login = await client.post("/admin/login", data={"username": "admin-operator", "password": "password"})
    assert login.status_code == 302

    body = {"username": "from-form", "password": "first", "energy": "8"}
    invalid = await client.post("/admin/user/create", data={**body, "password": ""})
    assert invalid.status_code == 400
    assert await db_session.scalar(select(User.id).where(User.username == body["username"])) is None
    created = await client.post("/admin/user/create", data=body)
    assert created.status_code == 302
    query = select(User.id, User.created_at, User.password, User.energy).where(User.username == body["username"])
    original = (await db_session.execute(query)).one()
    assert await verify_password("first", original.password)

    path = f"/admin/user/edit/{original.id}"
    response = await client.post(path, data={**body, "password": "second", "energy": "9"})
    assert response.status_code == 302
    changed = (await db_session.execute(query)).one()
    assert changed.created_at == original.created_at
    assert changed.energy == 9
    assert await verify_password("second", changed.password)

    form = await client.get(path)
    assert form.status_code == 200
    assert changed.password not in form.text
    response = await client.post(path, data={**body, "password": "", "energy": "10"})
    assert response.status_code == 302
    unchanged = (await db_session.execute(query)).one()
    assert unchanged.password == changed.password
    assert unchanged.energy == 10
