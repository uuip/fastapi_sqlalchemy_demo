import os
import subprocess
import sys

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.db_config import DatabaseSettings, database_connect_args


@pytest.mark.parametrize(
    "raw",
    [
        "postgresql+psycopg://user:password@localhost/db",
        "postgresql+psycopg://user:p%40ss@localhost/db?options=-c%20timezone%3DAsia%2FTokyo",
        "mysql+pymysql://user:p%40ss@localhost/db?init_command=SET%20time_zone%3D%27%2B09%3A00%27",
        "sqlite:///./test.db?z=%2f&a=1",
        "invalid-timezone-url",
    ],
)
def test_db_url_preserved_verbatim(raw):
    assert Settings(db_url=raw, secret_key="s" * 32, _env_file=None).db_url == raw


def test_jwt_expire_days_default_and_bounds(monkeypatch):
    monkeypatch.delenv("JWT_EXPIRE_DAYS", raising=False)
    s = Settings(db_url="postgresql://u:p@localhost/db", secret_key="s" * 32, _env_file=None)
    assert s.jwt_expire_days == 30

    for bad_days in (0, -5):
        with pytest.raises(ValidationError, match="jwt_expire_days"):
            Settings(
                db_url="postgresql://u:p@localhost/db", secret_key="s" * 32, jwt_expire_days=bad_days, _env_file=None
            )


def test_database_connect_args_sets_shanghai_timezone_for_postgresql():
    args = database_connect_args("postgresql+psycopg://u:p@localhost/db?options=-c%20search_path%3Dteam")
    assert args == {"options": "-c search_path=team -c timezone=Asia/Shanghai"}
    assert database_connect_args("sqlite:///./test.db") == {}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgresql://demo:p%40ss@demo-pg-rw:5432/demo?sslmode=require",
            "postgresql+psycopg://demo:p%40ss@demo-pg-rw:5432/demo?sslmode=require",
        ),
        ("postgres://demo:pass@localhost/db", "postgresql+psycopg://demo:pass@localhost/db"),
        ("postgresql+psycopg://demo:pass@localhost/db", "postgresql+psycopg://demo:pass@localhost/db"),
        ("sqlite+aiosqlite:///./test.db", "sqlite+aiosqlite:///./test.db"),
    ],
)
def test_async_db_url_adds_psycopg_driver_for_bare_postgresql_urls(raw, expected):
    settings = DatabaseSettings(db_url=raw, _env_file=None)
    assert "async_db_url" in DatabaseSettings.model_computed_fields
    assert settings.async_db_url == expected
    assert settings.model_dump()["async_db_url"] == expected


@pytest.mark.parametrize("key", ["", "x" * 31, "密" * 10])
def test_secret_key_rejects_fewer_than_32_bytes(key):
    with pytest.raises(ValidationError, match="secret_key"):
        Settings(db_url="postgresql://localhost/unit", secret_key=key, _env_file=None)


def test_secret_key_strips_surrounding_whitespace():
    s = Settings(db_url="postgresql://localhost/unit", secret_key=f"  {'s' * 32}\n", _env_file=None)
    assert s.secret_key == "s" * 32


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_empty_openapi_url_normalizes_to_none(raw):
    s = Settings(db_url="postgresql://localhost/unit", secret_key="s" * 32, openapi_url=raw, _env_file=None)
    assert s.openapi_url is None


def test_api_pool_settings(monkeypatch):
    monkeypatch.delenv("POOL_SIZE", raising=False)
    monkeypatch.delenv("MAX_OVERFLOW", raising=False)
    args = {"db_url": "postgresql://localhost/unit", "secret_key": "s" * 32, "_env_file": None}
    settings = Settings(**args)
    assert (settings.pool_size, settings.max_overflow) == (10, 5)
    with pytest.raises(ValidationError, match="pool_size"):
        Settings(**args, pool_size=0)
    with pytest.raises(ValidationError, match="max_overflow"):
        Settings(**args, max_overflow=-1)


def test_database_settings_ignore_api_configuration():
    env = os.environ | {
        "DB_URL": "postgresql+psycopg://unit.invalid/unit",
        "SECRET_KEY": "",
        "POOL_SIZE": "0",
        "MAX_OVERFLOW": "-1",
    }
    script = (
        "from app.db_config import DatabaseSettings\n"
        "s = DatabaseSettings(_env_file=None)\n"
        "assert s.db_url == 'postgresql+psycopg://unit.invalid/unit'\n"
    )
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=15)
