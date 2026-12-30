from unittest.mock import patch

from sqlalchemy import select

from app.models import Book
from app.services import auth
from tests.integration.helpers import create_user, login


async def test_deleted_user_token_cannot_create_books(client, db_session):
    user = await create_user(db_session, username="former-user")
    token = await login(client, username=user.username)
    client.headers["Authorization"] = f"Bearer {token}"
    before = await client.post("/books", json={"book_no": "before", "title": "Allowed"})
    assert before.status_code == 201

    await db_session.delete(user)
    await db_session.commit()
    after = await client.post("/books", json={"book_no": "after", "title": "Denied"})
    assert after.status_code == 401
    assert after.headers["www-authenticate"] == "Bearer"
    assert after.json() == {"code": 401, "msg": "Could not validate credentials", "data": None}
    assert (await db_session.scalars(select(Book.book_no))).all() == ["before"]


async def test_successful_authentication_does_not_build_unauthorized_errors(client, db_session):
    user = await create_user(db_session, username="valid-user")
    with patch.object(auth, "credentials_exception", wraps=auth.credentials_exception) as build_error:
        token = await login(client, username=user.username)
        assert (await auth.authenticate_token(db_session, token)).id == user.id
        build_error.assert_not_called()


async def test_login_returns_bearer_token(client, db_session):
    await create_user(db_session, username="login-user", age=10)

    rsp = await client.post("/token", json={"username": "login-user", "password": "password"})

    assert rsp.status_code == 200
    body = rsp.json()
    assert body["code"] == 200
    assert body["data"]["token_type"] == "bearer"
    assert body["data"]["access_token"]


async def test_login_rejects_wrong_password(client, db_session):
    await create_user(db_session, username="login-user", age=10)

    rsp = await client.post("/token", json={"username": "login-user", "password": "wrong"})

    assert rsp.status_code == 401
    assert rsp.json() == {"code": 401, "msg": "Incorrect username or password", "data": None}
    assert rsp.headers["www-authenticate"] == "Bearer"


async def test_login_rejects_missing_user(client):
    rsp = await client.post("/token", json={"username": "missing-user", "password": "password"})

    assert rsp.status_code == 401
    assert rsp.json() == {"code": 401, "msg": "Incorrect username or password", "data": None}
