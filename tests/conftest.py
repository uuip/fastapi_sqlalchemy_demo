import logging
import os
from importlib.util import find_spec
from unittest.mock import patch

import pytest
from pydantic_settings import BaseSettings

# Load the application once with test values, then restore the real DB_URL for the safety check.
with (
    patch.object(
        BaseSettings,
        "settings_customise_sources",
        lambda cls, init_settings, env_settings, **_: (init_settings, env_settings),
    ),
    patch.dict(
        os.environ,
        DB_URL="postgresql+psycopg://unit.invalid/unit",
        SECRET_KEY="test-secret-key-for-unit-tests-32b",
        POOL_SIZE="10",
        MAX_OVERFLOW="5",
        JWT_EXPIRE_DAYS="30",
        OPENAPI_URL="/openapi.json",
        CORS_ORIGINS='["*"]',
    ),
):
    from app.config import settings


@pytest.fixture
def test_settings(monkeypatch):
    for field, value in settings.model_copy(deep=True):
        monkeypatch.setattr(settings, field, value)
    return settings


@pytest.fixture
def request_logs(caplog):
    caplog.set_level(logging.INFO, logger="app.core.logging")
    with caplog.filtering(logging.Filter("app.core.logging")):
        yield caplog


@pytest.fixture
def admin_views():
    if find_spec("sqladmin") is None or find_spec("app.admin") is None:
        pytest.skip("Requires the admin group and app/admin.py")
    from app import admin

    return admin
