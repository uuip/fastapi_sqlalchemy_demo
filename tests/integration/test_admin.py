import pytest
from sqlalchemy import select
from starlette.requests import Request

from app.core.password import verify_password
from app.models import User
from tests.integration.helpers import create_user

pytestmark = pytest.mark.usefixtures("admin_views", "app")


@pytest.mark.parametrize("action", ["create", "edit"])
async def test_admin_rejects_duplicate_username_without_changing_accounts(client, db_session, action):
    await create_user(db_session, username="operator")
    target = await create_user(db_session, username="target", age=10)
    login = await client.post("/admin/login", data={"username": "operator", "password": "password"})
    assert login.status_code == 302
    query = select(User.id, User.username, User.password, User.age).order_by(User.id)
    before = (await db_session.execute(query)).all()

    path = "/admin/user/create" if action == "create" else f"/admin/user/edit/{target.id}"
    response = await client.post(path, data={"username": "operator", "password": "replacement", "age": "20"})
    assert response.status_code == 400
    assert "Username already exists" in response.text
    assert (await db_session.execute(query)).all() == before


async def test_admin_preserves_and_replaces_password_hashes(db_session, admin_views):
    view = admin_views.UserAdmin()
    request = Request({"type": "http", "method": "POST", "path": "/admin/user/create", "session": {}})

    created = await view.insert_model(request, {"username": "admin-created", "password": "old-pw", "age": 10})
    original_hash = await db_session.scalar(select(User.password).where(User.id == created.id))
    assert await verify_password("old-pw", original_hash)

    await view.update_model(request, str(created.id), {"password": original_hash, "age": 20})
    unchanged_hash = await db_session.scalar(select(User.password).where(User.id == created.id))
    assert unchanged_hash == original_hash
    assert await verify_password("old-pw", unchanged_hash)

    await view.update_model(request, str(created.id), {"password": "new-pw", "age": 30})
    updated_hash = await db_session.scalar(select(User.password).where(User.id == created.id))
    assert await verify_password("new-pw", updated_hash)
    assert not await verify_password("old-pw", updated_hash)


async def test_admin_form_edits_user_without_overwriting_timestamps_or_password(client, db_session, test_settings):
    from itsdangerous import TimestampSigner

    await create_user(db_session, username="admin-operator")
    login = await client.post("/admin/login", data={"username": "  admin-operator  ", "password": "password"})
    assert login.status_code == 302
    assert not TimestampSigner(test_settings.secret_key).validate(client.cookies["session"])

    body = {"username": "from-form", "password": "first", "age": "8"}
    invalid = await client.post("/admin/user/create", data={**body, "password": ""})
    assert invalid.status_code == 400
    assert await db_session.scalar(select(User.id).where(User.username == body["username"])) is None
    created = await client.post("/admin/user/create", data={**body, "username": "  from-form  "})
    assert created.status_code == 302
    query = select(User.id, User.created_at, User.password, User.age).where(User.username == body["username"])
    original = (await db_session.execute(query)).one()
    assert original.age == 8
    assert await verify_password("first", original.password)

    path = f"/admin/user/edit/{original.id}"
    response = await client.post(path, data={**body, "password": "second", "age": "9"})
    assert response.status_code == 302
    changed = (await db_session.execute(query)).one()
    assert changed.created_at == original.created_at
    assert changed.age == 9
    assert await verify_password("second", changed.password)

    form = await client.get(path)
    assert form.status_code == 200
    assert changed.password not in form.text
    response = await client.post(path, data={**body, "password": "", "age": "10"})
    assert response.status_code == 302
    unchanged = (await db_session.execute(query)).one()
    assert unchanged.password == changed.password
    assert unchanged.age == 10


async def test_admin_can_rename_user_without_changing_existing_age(client, db_session):
    user = await create_user(db_session, username="existing", age=151)
    login = await client.post("/admin/login", data={"username": user.username, "password": "password"})
    assert login.status_code == 302

    response = await client.post(
        f"/admin/user/edit/{user.id}", data={"username": "renamed", "password": "", "age": "151"}
    )
    assert response.status_code == 302
    await db_session.refresh(user)
    assert (user.username, user.age) == ("renamed", 151)


async def test_admin_form_rejects_invalid_usernames(client, db_session):
    await create_user(db_session, username="admin-operator")
    login = await client.post("/admin/login", data={"username": "admin-operator", "password": "password"})
    assert login.status_code == 302
    assert (await client.get("/admin/user/create")).status_code == 200

    body = {"password": "pw", "age": "0"}
    blank = await client.post("/admin/user/create", data={**body, "username": "   "})
    assert blank.status_code == 400
    upload = await client.post("/admin/user/create", data=body, files={"username": ("name.txt", b"alice")})
    assert upload.status_code == 400
    assert (await db_session.scalars(select(User.username))).all() == ["admin-operator"]
