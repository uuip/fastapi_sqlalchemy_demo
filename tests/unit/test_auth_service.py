import threading
from dataclasses import dataclass

import pytest
from jwt import PyJWTError

from app.core.password import hash_password_sync, password_hash
from app.core.token import create_token
from app.schemas.auth import LoginRequest
from app.services import auth as auth_service


def test_login_request_strips_username_but_preserves_password_whitespace():
    req = LoginRequest(username="  alice  ", password="  secret  ")
    assert req.username == "alice"
    assert req.password == "  secret  "

    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        LoginRequest(username="   ", password="secret")


class FakeSession:
    def __init__(self, result):
        self.result = result
        self.statements = []
        self.gets = []

    async def scalar(self, statement):
        self.statements.append(statement)
        return self.result

    async def get(self, model, ident):
        self.gets.append((model, ident))
        return self.result


@dataclass
class UserStub:
    id: int
    username: str
    password: str


def test_credentials_exception_uses_bearer_challenge():
    exc = auth_service.credentials_exception("bad token")

    assert exc.status_code == 401
    assert exc.msg == "bad token"
    assert exc.headers == {"WWW-Authenticate": "Bearer"}


async def test_login_user_returns_token_for_valid_password():
    user = UserStub(id=42, username="alice", password=hash_password_sync("password"))
    session = FakeSession(user)

    token = await auth_service.login_user(session, username="alice", password="password")
    payload = auth_service.decode_token(token.access_token)

    assert token.token_type == "bearer"
    assert payload["id"] == 42
    assert len(session.statements) == 1


async def test_login_user_rejects_missing_user():
    session = FakeSession(None)

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.login_user(session, username="missing", password="password")

    assert exc_info.value.status_code == 401
    assert exc_info.value.msg == "Incorrect username or password"


async def test_login_user_rejects_wrong_password():
    user = UserStub(id=1, username="alice", password=hash_password_sync("password"))
    session = FakeSession(user)

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.login_user(session, username="alice", password="wrong")

    assert exc_info.value.status_code == 401
    assert exc_info.value.msg == "Incorrect username or password"


async def test_authenticate_token_returns_user_for_valid_token():
    user = UserStub(id=7, username="alice", password=hash_password_sync("password"))
    session = FakeSession(user)
    token = create_token({"id": user.id}).access_token

    result = await auth_service.authenticate_token(session, token)

    assert result is user


async def test_authenticate_token_rejects_invalid_token():
    session = FakeSession(None)

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.authenticate_token(session, "not-a-jwt")

    assert exc_info.value.status_code == 401
    assert exc_info.value.msg == "Could not validate credentials"


async def test_authenticate_token_rejects_token_without_user_id():
    session = FakeSession(None)
    token = create_token({"sub": "alice"}).access_token

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.authenticate_token(session, token)

    assert exc_info.value.status_code == 401


@pytest.mark.parametrize("bad_id", ["7", True, None])
async def test_authenticate_token_rejects_non_int_user_id(bad_id):
    session = FakeSession(None)
    token = create_token({"id": bad_id}).access_token

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.authenticate_token(session, token)

    assert exc_info.value.status_code == 401
    assert session.gets == []


async def test_authenticate_token_rejects_missing_user():
    session = FakeSession(None)
    token = create_token({"id": 999}).access_token

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.authenticate_token(session, token)

    assert exc_info.value.status_code == 401


async def test_authenticate_token_propagates_decode_errors_as_unauthorized(monkeypatch):
    def raise_jwt_error(token):
        raise PyJWTError("bad token")

    monkeypatch.setattr(auth_service, "decode_token", raise_jwt_error)
    session = FakeSession(None)

    with pytest.raises(auth_service.ApiException) as exc_info:
        await auth_service.authenticate_token(session, "bad")

    assert exc_info.value.status_code == 401


async def test_login_verifies_password_outside_the_event_loop(monkeypatch):
    main_thread = threading.get_ident()
    threads = []
    real_verify = password_hash.verify

    def record_verify_thread(plain, hashed):
        threads.append(threading.get_ident())
        return real_verify(plain, hashed)

    monkeypatch.setattr(password_hash, "verify", record_verify_thread)
    user = UserStub(id=1, username="thread-user", password=hash_password_sync("password"))

    token = await auth_service.login_user(FakeSession(user), username=user.username, password="password")

    assert token.access_token
    assert len(threads) == 1
    assert threads[0] != main_thread


async def test_missing_user_still_verifies_one_argon2_hash(monkeypatch):
    verified = []
    verify = password_hash.verify

    def track(plain, hashed):
        verified.append(hashed)
        return verify(plain, hashed)

    monkeypatch.setattr(password_hash, "verify", track)
    with pytest.raises(auth_service.ApiException) as error:
        await auth_service.login_user(FakeSession(None), username="missing", password="password")
    assert error.value.status_code == 401
    assert len(verified) == 1
    assert verified[0].startswith("$argon2id$")
