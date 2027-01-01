import logging
import os
import subprocess
import sys

import pytest

from app.core.logging import LogContentFilter, TZFormatter, pretty_data, redact_data


def _console_record(record: logging.LogRecord) -> logging.LogRecord:
    filtered = LogContentFilter().filter(record)
    assert isinstance(filtered, logging.LogRecord)
    assert filtered is not record
    return filtered


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/health?probe=1", None),
        ("/health/details?q=private", "/health/details"),
        ("/books", "/books"),
    ],
)
def test_access_filter_only_suppresses_exact_health_path(target, expected):
    args = ("client", "GET", target, "1.1", 200)
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s "%s %s HTTP/%s" %d', args, None)
    if expected is None:
        assert LogContentFilter().filter(record) is False
    else:
        assert _console_record(record).getMessage() == f'client "GET {expected} HTTP/1.1" 200'
    assert record.args == args


def test_filter_preserves_named_numeric_format_and_encoded_non_secret_keys():
    values = {"count": 7, "value": "private"}
    message = "count=%(count)03d &%%74oken=%(value)s&%%70age=2"
    record = logging.LogRecord("app", logging.INFO, __file__, 1, message, (values,), None)
    assert _console_record(record).getMessage() == "count=007 &%74oken=...&%70age=2"
    assert values == {"count": 7, "value": "private"}


def test_filter_masks_nested_query_keys_in_urls_and_tracebacks():
    message = "http.url=/items?password[]=first&user[token]=second&token_count=3"
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, message, (), None)
    record.exc_text = "ValueError: ?auth.api_key=third&password%5B0%5D=fourth"
    filtered = _console_record(record)
    assert filtered.getMessage() == "http.url=/items?password[]=...&user[token]=...&token_count=3"
    assert filtered.exc_text == "ValueError: ?auth.api_key=...&password%5B0%5D=..."


@pytest.mark.parametrize(
    "key",
    ["token.value", "user[PassWord].value", "auth.token[0].id", "api%5Fkey.name", "user%5Btoken%5D"],
)
def test_same_sensitive_path_in_data_text_and_traceback(key):
    message = f"http.url=/items?{key}=private&token_count=3"
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, message, (), None)
    record.exc_text = f'ValueError: {{"{key}": "private value", "label": "ok"}}'

    assert redact_data({key: "private", "token_count": 3}) == {key: "***", "token_count": 3}
    filtered = _console_record(record)
    assert filtered.getMessage() == f"http.url=/items?{key}=...&token_count=3"
    assert filtered.exc_text == f'ValueError: {{"{key}": "...", "label": "ok"}}'


def test_console_redacts_cached_traceback_and_shortens_inline_image():
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, "image=data:image/png;base64,ABCDE12345", (), None)
    record.exc_text = 'ValueError: {"Password": "private value"}'
    record.created = 0.125
    assert TZFormatter("%(asctime)s %(message)s").format(_console_record(record)) == (
        '1970-01-01T08:00:00.125+08:00 image=data:image/png;base64,ABCDE...\nValueError: {"Password": "..."}'
    )
    assert record.exc_text == 'ValueError: {"Password": "private value"}'


def test_console_keeps_bare_base64_and_ordinary_long_strings():
    message = f"raw={'ABCDE12345' * 100} label={'long text ' * 100}"
    record = logging.LogRecord("app", logging.INFO, __file__, 1, message, (), None)
    assert TZFormatter("%(message)s").format(_console_record(record)) == message


def test_filter_keeps_exception_info_and_masks_formatted_traceback():
    try:
        raise ValueError("api_key=TRACEBACK_SECRET")
    except ValueError:
        info = sys.exc_info()
        record = logging.LogRecord("app", logging.ERROR, __file__, 1, "failed %s", ("upload",), info)

    filtered = _console_record(record)
    output = logging.Formatter().format(filtered)
    assert filtered.exc_info is info
    assert record.exc_text is None
    assert output.startswith("failed upload\nTraceback")
    assert output.endswith("ValueError: api_key=...")
    assert "TRACEBACK_SECRET" not in output


def test_pretty_data_formats_structures_and_leaves_text_untouched():
    assert pretty_data({"key": "value"}) == "{'key': 'value'}"
    assert pretty_data([1, 2, 3]) == "[1, 2, 3]"
    assert pretty_data("plain string message") == "plain string message"


def test_pretty_data_keeps_long_strings_unbroken_for_console_redaction():
    payload = {
        "item": {
            "name": "password=BodyInlineSecret444 authorization=Bearer BodyBearer555",
            "note": 'password: "a long secret phrase with spaces"',
            "avatar": "data:image/png;base64, " + "A" * 100,
        },
        "item2": 1,
    }
    formatted = pretty_data(payload)
    assert "authorization=Bearer BodyBearer555" in formatted
    assert "\n" in formatted

    record = logging.LogRecord("app.core.logging", logging.INFO, __file__, 1, "POST /body: %s", (formatted,), None)
    rendered = TZFormatter("%(message)s").format(_console_record(record))
    assert "BodyInlineSecret444" not in rendered
    assert "BodyBearer555" not in rendered
    assert "a long secret phrase with spaces" not in rendered
    assert "A" * 20 not in rendered
    assert "'name': 'password=... authorization=...'" in rendered
    assert "'note': 'password: \"...\"'" in rendered
    assert "'avatar': 'data:image/png;base64,AAAAA...'" in rendered


def _run_logging_example(script: str, level: str | None) -> str:
    env = os.environ | {
        "TZ": "UTC",
        "DB_URL": "postgresql+psycopg://unit.invalid/unit",
        "POOL_SIZE": "10",
        "MAX_OVERFLOW": "5",
        "CORS_ORIGINS": '["*"]',
        "JWT_EXPIRE_DAYS": "30",
        "OPENAPI_URL": "/openapi.json",
        "SECRET_KEY": "test-secret-key-for-unit-tests-32b",
    }
    if level is None:
        env.pop("LOG_LEVEL", None)
    else:
        env["LOG_LEVEL"] = level
    # Turn off .env loading before the subprocess imports the app.
    isolated = (
        "from pydantic_settings import BaseSettings\n"
        "BaseSettings.settings_customise_sources = lambda cls, init_settings, env_settings, **_: "
        "(init_settings, env_settings)\n" + script
    )
    result = subprocess.run(
        [sys.executable, "-c", isolated], env=env, capture_output=True, text=True, timeout=15, check=True
    )
    return result.stdout + result.stderr


def test_setup_logging_reconfigures_console_without_duplicate_output():
    script = """
import logging
import sys
from app.core.logging import setup_logging

logging.basicConfig(level=logging.WARNING)
setup_logging()
setup_logging()
(console,) = logging.getLogger().handlers
assert type(console) is logging.StreamHandler
assert "opentelemetry.instrumentation.logging" not in sys.modules
logging.getLogger("app.demo").debug("example token=supersecret123")
"""
    output = _run_logging_example(script, "debug")
    assert output.count("example token=") == 1
    assert "[DEBUG] example token=..." in output
    assert "supersecret123" not in output


def test_application_logging_uses_shanghai_time_and_filters_uvicorn_output():
    # Run Uvicorn's own logging setup before it imports the app.
    script = """
import logging
from uvicorn import Config

Config("app.main:app").load()

logger = logging.getLogger("app.demo")
record = logger.makeRecord("app.demo", logging.INFO, "demo.py", 17, "hello", (), None)
record.created = 1767225600
logger.handle(record)
logger.debug("image %s", "data:image/png;base64,abcdefghijk")
logging.getLogger("uvicorn.error").debug("server started")
logger.info("/items?token=example-value&PassWord=x&secret_key=hidden&page=1")
"""
    output = _run_logging_example(script, "debug")
    assert "[2026-01-01T08:00:00.000+08:00][app.demo:demo.py:17][INFO] hello" in output
    assert "[DEBUG] image data:image/png;base64,abcde..." in output
    assert "[uvicorn.error:" in output
    assert "[DEBUG] server started" in output
    assert output.count("server started") == 1
    assert output.count("/items?token=...&PassWord=...&secret_key=...&page=1") == 1
    assert "example-value" not in output
    assert "abcdefghijk" not in output


def test_authorization_redaction_preserves_surrounding_log_fields():
    script = """
import logging
from app.core.logging import setup_logging

logging.basicConfig()
setup_logging()
logger = logging.getLogger("app.demo")
logger.error("Authorization=Bearer %s&count=3", "first-secret")
logger.error("headers: aUtHoRiZaTiOn: bEaReR  %s status=401", "second-secret")
logger.error("headers=%s", {"Authorization": "Basic third-secret=="})
logger.error("url=/items?access%%5Ftoken=%s&page=2", "fourth-secret")
logger.error("Authorization: %s", "fifth-secret")
"""
    output = _run_logging_example(script, "info")
    assert "secret" not in output
    assert "Authorization=...&count=3" in output
    assert "headers: aUtHoRiZaTiOn: ... status=401" in output
    assert "headers={'Authorization': '...'}" in output
    assert "url=/items?access%5Ftoken=...&page=2" in output
    assert "Authorization: ..." in output


def test_credentials_are_masked_in_dicts_json_and_exception_text():
    script = """
import json
import logging
from app.core.logging import setup_logging

setup_logging()
logger = logging.getLogger("app.demo")
data = {"password": 'a "secret" phrase', "items": [{"Api_Key": "secret-key", "label": "visible"}]}
logger.error("details=%s", data)
logger.info(json.dumps(data))
logger.error({"api-key": ["secret-list-value"]})
logger.info("values=%s", {"token": {"value": "secret-dict-value"}})
logger.info("token=%(token)d page=%(page)d", {"token": 72491, "page": 2})
assert data["items"][0]["Api_Key"] == "secret-key"
try:
    raise ValueError("denied ?api%5Fkey=secret-value&count=2")
except ValueError:
    logger.exception("X-API-Key: secret-header")
"""
    output = _run_logging_example(script, "info")
    assert "secret" not in output
    assert output.count("visible") == 2
    assert "token=... page=2" in output
    assert "72491" not in output
    assert "api%5Fkey=...&count=2" in output
    assert "X-API-Key: ..." in output


def test_exception_redaction_preserves_chained_traceback():
    script = """
import logging
from app.core.logging import setup_logging

setup_logging()
try:
    try:
        raise ValueError("denied Authorization=Bearer inner-secret")
    except ValueError as cause:
        raise RuntimeError("failed ?token=outer-secret&page=1") from cause
except RuntimeError:
    logging.getLogger("app.demo").exception("Authorization: Bearer %s", "message-secret")
"""
    output = _run_logging_example(script, "info")
    assert "secret" not in output
    assert output.count("Traceback (most recent call last):") == 2
    assert "ValueError: denied Authorization=..." in output
    assert "RuntimeError: failed ?token=...&page=1" in output


def test_uvicorn_access_logging_can_stay_disabled():
    script = """
import logging
from uvicorn import Config

Config("app.main:app", access_log=False).load()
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

Config("app.main:app", log_level="debug").load()
logging.getLogger("app.demo").debug("debug via cli")
logging.getLogger("uvicorn.error").debug("uvicorn debug via cli")
"""
    output = _run_logging_example(script, None)
    assert "[DEBUG] debug via cli" in output
    assert "[DEBUG] uvicorn debug via cli" in output


def test_unifying_uvicorn_preserves_error_handler_threshold():
    script = """
import io
import logging
from uvicorn import Config
from app.core.logging import setup_logging, unify_uvicorn_logging

Config("app.main:app", log_level="info").configure_logging()
setup_logging()
errors = io.StringIO()
handler = logging.StreamHandler(errors)
handler.setLevel(logging.ERROR)
logging.getLogger().addHandler(handler)
unify_uvicorn_logging()

logger = logging.getLogger("app.demo")
logger.info("request started")
logger.error("request failed")
assert errors.getvalue().splitlines() == ["request failed"]
"""
    output = _run_logging_example(script, None)
    assert output.count("request started") == 1
    assert output.count("request failed") == 1


def test_setup_logging_leaves_uvicorn_untouched_without_unify():
    script = """
import logging
from uvicorn import Config
from app.core.logging import setup_logging

Config("app.main:app").configure_logging()
uvicorn_handlers = logging.getLogger("uvicorn").handlers.copy()
access_handlers = logging.getLogger("uvicorn.access").handlers.copy()

setup_logging()
assert logging.getLogger("uvicorn").handlers == uvicorn_handlers
assert logging.getLogger("uvicorn.access").handlers == access_handlers
assert logging.getLogger("uvicorn.access").propagate is False
logging.getLogger("app.demo").info("app still formatted")
"""
    output = _run_logging_example(script, "info")
    assert "[app.demo:" in output
    assert "[INFO] app still formatted" in output


def test_uvicorn_logs_requests_opt_in_parameters_and_exceptions_once():
    script = """
import asyncio
import logging
import socket
import httpx
from uvicorn import Config, Server

config = Config("app.main:app")
config.load()
from app.main import api

# The in-process HTTP client logs the full URL on its own, separate from the server.
logging.getLogger("httpx").setLevel(logging.WARNING)

@api.get("/boom")
async def boom():
    raise RuntimeError("kaboom")

async def main():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = Server(config)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(5):
            while not server.started:
                await asyncio.sleep(0.02)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            for path in ("/health", "/health?probe=1"):
                response = await client.get(path)
                assert response.status_code == 200 and response.json() == {"ok": True}
            assert (await client.get("/healthz")).status_code == 404
            response = await client.get(
                "/example/query-params?q=visible-query&token=hidden-token&password%5B%5D=hidden-array"
            )
            assert response.json() == ["visible-query", None, None]
            payload = {"item": {"name": "visible-body", "password": "hidden-password"}, "item2": 5}
            response = await client.post("/example/json-body", json=payload)
            assert response.json() == [{"name": "visible-body", "description": None}, 5]
            response = await client.get("/boom?extra=unlogged-query", headers={"Origin": "http://example.com"})
            assert response.status_code == 500
            assert response.json() == {"code": 500, "msg": "Internal server error", "data": None}
            assert response.headers["access-control-allow-origin"] == "*"
    finally:
        server.should_exit = True
        await task

asyncio.run(main())
"""
    output = _run_logging_example(script, "info")
    assert '"GET /health HTTP/' not in output
    assert output.count("[uvicorn.access:") == 4
    assert output.count('"GET /healthz HTTP/1.1" 404') == 1
    assert output.count('"GET /example/query-params HTTP/1.1" 200') == 1
    assert output.count('"POST /example/json-body HTTP/1.1" 200') == 1
    assert output.count('"GET /boom HTTP/1.1" 500') == 1
    assert output.count("visible-query") == output.count("visible-body") == 1
    assert not any(value in output for value in ("hidden-token", "hidden-array", "hidden-password", "unlogged-query"))
    assert output.count("Traceback (most recent call last):") == 1
    assert output.count("RuntimeError: kaboom") == 1
    assert output.count("Exception in ASGI application") == 1
