from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock, sentinel

import pytest
from starlette.datastructures import FormData

from app.core.exceptions import ApiException
from app.schemas.auth import Token


class RequestStub:
    def __init__(self, form_data=None, session=None):
        self._form_data = form_data or {}
        self.session = session or {}

    async def form(self):
        return self._form_data


@pytest.fixture
def session_factory(admin_views, monkeypatch):
    factory = Mock(return_value=nullcontext(sentinel.session))
    monkeypatch.setattr(admin_views.db, "session_factory", factory)
    return factory


@pytest.fixture
def auth(admin_views):
    return admin_views.AdminAuth(secret_key="secret")


async def test_admin_login_rejects_missing_username_without_opening_session(auth, session_factory):
    assert await auth.login(RequestStub({"password": "password"})) is False
    session_factory.assert_not_called()


@pytest.mark.parametrize(
    ("username", "password"),
    [(object(), "password"), ("alice", object()), ("  ", "password"), ("alice", ""), ("alice", "p" * 129)],
)
async def test_admin_login_rejects_invalid_form_values(auth, session_factory, username, password):
    session_factory.side_effect = AssertionError("Invalid form data must not open a database session")
    assert await auth.login(RequestStub({"username": username, "password": password})) is False


def test_user_admin_excludes_password_from_details(admin_views):
    from app.models import User

    assert User.password in admin_views.UserAdmin.column_details_exclude_list


def test_user_form_trims_username_and_rejects_negative_age(admin_views):
    invalid_age_form = admin_views.UserForm(FormData({"username": "  alice  ", "password": "pw", "age": "-1"}))
    assert invalid_age_form.validate() is False
    assert set(invalid_age_form.errors) == {"age"}
    assert invalid_age_form.username.data == "alice"


async def test_admin_login_stores_token_when_credentials_are_valid(auth, session_factory, admin_views, monkeypatch):
    login = AsyncMock(return_value=Token(access_token="admin-token"))
    monkeypatch.setattr(admin_views, "login_user", login)
    request = RequestStub({"username": "  alice  ", "password": " password "})

    assert await auth.login(request) is True
    assert request.session == {"token": "admin-token"}
    session_factory.assert_called_once_with()
    login.assert_awaited_once_with(sentinel.session, username="alice", password=" password ")


async def test_admin_login_returns_false_when_service_rejects_credentials(
    auth, session_factory, admin_views, monkeypatch
):
    login = AsyncMock(side_effect=ApiException("bad credentials"))
    monkeypatch.setattr(admin_views, "login_user", login)
    request = RequestStub({"username": "alice", "password": "wrong"})

    assert await auth.login(request) is False
    assert request.session == {}
    login.assert_awaited_once_with(sentinel.session, username="alice", password="wrong")


async def test_admin_authenticate_returns_false_without_token(auth, session_factory):
    assert await auth.authenticate(RequestStub()) is False
    session_factory.assert_not_called()


async def test_admin_authenticate_returns_true_for_valid_token(auth, session_factory, admin_views, monkeypatch):
    authenticate = AsyncMock(return_value=sentinel.user)
    monkeypatch.setattr(admin_views, "authenticate_token", authenticate)

    assert await auth.authenticate(RequestStub(session={"token": "admin-token"})) is True
    session_factory.assert_called_once_with()
    authenticate.assert_awaited_once_with(sentinel.session, "admin-token")


async def test_admin_authenticate_returns_false_when_token_is_rejected(auth, session_factory, admin_views, monkeypatch):
    authenticate = AsyncMock(side_effect=ApiException("bad token"))
    monkeypatch.setattr(admin_views, "authenticate_token", authenticate)

    assert await auth.authenticate(RequestStub(session={"token": "bad"})) is False
    authenticate.assert_awaited_once_with(sentinel.session, "bad")
