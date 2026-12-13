import os
from pathlib import Path

import pytest

UNIT_SECRET = "test-secret-key-for-unit-tests-32b"

# Without an application URL, keep the integration suite's same-database guard effective in either collection order.
if not (Path(__file__).resolve().parents[2] / ".env").is_file():
    os.environ.setdefault("DB_URL", os.environ.get("TEST_DB_URL") or "postgresql+psycopg://localhost/unit")
    os.environ.setdefault("SECRET_KEY", UNIT_SECRET)


@pytest.fixture
def unit_settings(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "secret_key", UNIT_SECRET)
    monkeypatch.setattr(settings, "jwt_expire_days", 30)
    return settings
