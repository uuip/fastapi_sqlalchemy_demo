from datetime import UTC, datetime, timedelta

import jwt
import pytest
from jwt import PyJWTError

from app.core.token import create_token, decode_token
from app.schemas.auth import Token

pytestmark = pytest.mark.usefixtures("unit_settings")


def test_token_model_defaults():
    t = Token(access_token="abc")
    assert t.access_token == "abc"
    assert t.token_type == "bearer"


def test_create_decode_roundtrip():
    data = {"sub": "user123", "role": "admin"}
    tok = create_token(data)
    decoded = decode_token(tok.access_token)
    assert decoded["sub"] == "user123"
    assert decoded["role"] == "admin"
    assert "exp" in decoded


def test_create_token_with_custom_expiry():
    before = datetime.now(UTC)
    tok = create_token({"sub": "u1"}, expires_delta=timedelta(hours=1))
    decoded = decode_token(tok.access_token)
    expire = datetime.fromtimestamp(decoded["exp"], tz=UTC)
    assert (expire - before) >= timedelta(minutes=59)
    assert (expire - before) <= timedelta(minutes=61)


def test_create_token_with_zero_expiry(unit_settings):
    before = datetime.now(UTC)
    tok = create_token({"sub": "u1"}, expires_delta=timedelta(0))
    decoded = jwt.decode(
        tok.access_token, unit_settings.secret_key, algorithms=["HS256"], options={"verify_exp": False}
    )
    expire = datetime.fromtimestamp(decoded["exp"], tz=UTC)
    assert abs((expire - before).total_seconds()) <= 2


def test_create_token_default_expiry(unit_settings):
    unit_settings.jwt_expire_days = 7
    before = datetime.now(UTC)
    tok = create_token({"sub": "u1"})
    decoded = decode_token(tok.access_token)
    expire = datetime.fromtimestamp(decoded["exp"], tz=UTC)
    assert (expire - before).days >= 6
    assert (expire - before).days <= 7


def test_create_token_does_not_mutate_input():
    data = {"sub": "user1"}
    create_token(data)
    assert "exp" not in data


def test_decode_invalid_token():
    with pytest.raises(PyJWTError):
        decode_token("this.is.not.a.valid.jwt")


def test_decode_token_with_wrong_secret(unit_settings):
    unit_settings.secret_key = "secret-a" + "-" * 24
    tok = create_token({"sub": "u1"})
    unit_settings.secret_key = "secret-b" + "-" * 24
    with pytest.raises(PyJWTError):
        decode_token(tok.access_token)
