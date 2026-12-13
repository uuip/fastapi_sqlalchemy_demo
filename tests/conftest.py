import logging
from importlib.util import find_spec

import pytest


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
