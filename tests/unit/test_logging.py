import logging
import os
import subprocess
import sys

from app.core.logging import pretty_data, setup_logging
from app.core.logging_config import LogContentFilter


def test_setup_logging_preserves_existing_handlers_and_logs_once(caplog):
    handlers = logging.getLogger().handlers.copy()
    setup_logging()
    setup_logging()
    assert logging.getLogger().handlers == handlers
    for handler in handlers:
        assert sum(isinstance(f, LogContentFilter) for f in handler.filters) == 1
    with caplog.at_level(logging.INFO):
        logging.getLogger("app").info("example token=supersecret123")
    assert caplog.messages == ["example token=..."]


def test_pretty_data_formats_structures_and_leaves_text_untouched():
    assert pretty_data({"key": "value"}) == "{'key': 'value'}"
    assert pretty_data([1, 2, 3]) == "[1, 2, 3]"
    assert pretty_data("plain string message") == "plain string message"


def _run_logging_example(script: str, level: str | None) -> str:
    env = os.environ | {
        "TZ": "UTC",
        "DB_URL": "postgresql+psycopg://localhost/unit",
        "SECRET_KEY": "test-secret-key-for-unit-tests-32b",
    }
    if level is None:
        env.pop("LOG_LEVEL", None)
    else:
        env["LOG_LEVEL"] = level
    result = subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=15, check=True
    )
    return result.stdout + result.stderr


def test_application_logging_uses_shanghai_time_and_filters_uvicorn_output():
    # Exercise Uvicorn's own logging setup before it imports the application.
    script = """
import logging
from uvicorn import Config
from app.core.logging import unify_uvicorn_logging

Config("app.main:app").load()
unify_uvicorn_logging()
from app.main import create_app
create_app(include_admin=False)

logger = logging.getLogger("app.demo")
record = logger.makeRecord("app.demo", logging.INFO, "demo.py", 17, "hello", (), None)
record.created = 1767225600
logger.handle(record)
logger.debug("image %s", "data:image/png;base64,abcdefghijk")
logging.getLogger("uvicorn.error").debug("server started")
logging.getLogger("uvicorn.access").info(
    '%s - "%s %s HTTP/%s" %d', "localhost", "GET", "/items?token=example-value&page=1", "1.1", 200
)
"""
    output = _run_logging_example(script, "debug")
    assert "[2026-01-01T08:00:00.000+08:00][app.demo:demo.py:17][INFO] hello" in output
    assert "[DEBUG] image data:image/png;base64,abcde..." in output
    assert "[uvicorn.error:" in output
    assert "[uvicorn.access:" in output
    assert "[DEBUG] server started" in output
    assert output.count("server started") == 1
    assert output.count("/items?token=...&page=1") == 1
    assert "example-value" not in output
    assert "abcdefghijk" not in output


def test_uvicorn_access_logging_can_stay_disabled():
    script = """
import logging
from uvicorn import Config
from app.core.logging import unify_uvicorn_logging

Config("app.main:app", access_log=False).load()
unify_uvicorn_logging()
assert not logging.getLogger("uvicorn.access").hasHandlers()
logging.getLogger("app.demo").info("below threshold")
logging.getLogger("uvicorn.error").warning("above threshold")
"""
    output = _run_logging_example(script, "warning")
    assert "below threshold" not in output
    assert output.count("[WARNING] above threshold") == 1


def test_uvicorn_cli_log_level_is_respected_when_unified():
    script = """
import logging
from uvicorn import Config
from app.core.logging import unify_uvicorn_logging

Config("app.main:app", log_level="debug").load()
unify_uvicorn_logging()
logging.getLogger("app.demo").debug("debug via cli")
logging.getLogger("uvicorn.error").debug("uvicorn debug via cli")
"""
    output = _run_logging_example(script, None)
    assert "[DEBUG] debug via cli" in output
    assert "[DEBUG] uvicorn debug via cli" in output


def test_setup_logging_leaves_uvicorn_untouched_without_unify():
    script = """
import logging
from uvicorn import Config
from app.core.logging import setup_logging

Config("app.main:app").configure_logging()
uvicorn_handlers = logging.getLogger("uvicorn").handlers.copy()
access_handlers = logging.getLogger("uvicorn.access").handlers.copy()

assert setup_logging() is True
assert logging.getLogger("uvicorn").handlers == uvicorn_handlers
assert logging.getLogger("uvicorn.access").handlers == access_handlers
assert logging.getLogger("uvicorn.access").propagate is False
logging.getLogger("app.demo").info("app still formatted")
"""
    output = _run_logging_example(script, "info")
    assert "[app.demo:" in output
    assert "[INFO] app still formatted" in output
