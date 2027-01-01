import json
import logging
import logging.config
import os
import re
from copy import copy
from datetime import datetime
from pprint import PrettyPrinter
from typing import Any, ClassVar
from urllib.parse import unquote_plus

from fastapi import Request

from app.core.timezone import SHANGHAI_TZ

logger = logging.getLogger(__name__)

MAX_LOG_BODY_BYTES = 64 * 1024
SENSITIVE_FIELDS = frozenset(
    {
        "password",
        "token",
        "access_token",
        "refresh_token",
        "secret_key",
        "authorization",
        "api_key",
        "api-key",
        "apikey",
        "x-api-key",
    }
)


def is_sensitive_field(key: object) -> bool:
    """Match full path parts like user[password] and auth.token[0]."""
    parts = re.split(r"[\[\].]", unquote_plus(str(key)).casefold())
    return not SENSITIVE_FIELDS.isdisjoint(parts)


class LogContentFilter(logging.Filter):
    """Hide secrets only in the console copy of a log, without changing other handlers."""

    _credential_re = re.compile(
        rf"(?<![\w%-])(?P<key>{'|'.join(SENSITIVE_FIELDS)}|[\w-]*%[\w%-]+)"
        r"""(?P<sep>(?:[.\[\]][\w%.\[\]-]*)?["']?[ \t]*[:=][ \t]*)"""
        r"""(?P<value>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?:(?:bearer|basic)[ \t]+)?[^&\s"']+)""",
        re.IGNORECASE,
    )

    @staticmethod
    def _mask(match: re.Match[str]) -> str:
        if not is_sensitive_field(match["key"]):
            return match[0]
        value = match["value"]
        quote = value[0] if value[0] in "\"'" else ""
        return f"{match['key']}{match['sep']}{quote}...{quote}"

    def filter(self, record: logging.LogRecord) -> logging.LogRecord | bool:
        args = record.args
        # Only routes with log_request should print query parameters.
        if record.name == "uvicorn.access":
            match args:
                case (client, method, str(target), version, status):
                    path = target.partition("?")[0]
                    if path == "/health":
                        return False
                    args = (client, method, path, version, status)

        record = copy(record)
        record.msg = redact_data(record.msg)
        # Keep numbers as numbers for named fields like token=%(token)d.
        if args and not (isinstance(args, dict) and "%(" in str(record.msg)):
            record.args = redact_data(args)

        message = record.getMessage()
        redacted = self._credential_re.sub(self._mask, message)
        if redacted != message:
            record.msg = redacted
            record.args = ()

        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self._credential_re.sub(self._mask, record.exc_text)
        return record


class TZFormatter(logging.Formatter):
    _b64_re = re.compile(r"(data:image/[^;]+;base64,)\s*([A-Za-z0-9+/=]{5})[A-Za-z0-9+/=]+")

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        if "data:image/" in text:
            return self._b64_re.sub(r"\1\2...", text)
        return text

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        ct = datetime.fromtimestamp(record.created, tz=SHANGHAI_TZ)
        return ct.isoformat(timespec="milliseconds")


def build_logging_config(log_level: int | str) -> dict[str, Any]:
    return {
        "version": 1,
        "disable_existing_loggers": False,  # Keep logs from third-party libraries working.
        "formatters": {
            "standard": {
                "()": TZFormatter,
                "fmt": "[%(asctime)s][%(name)s:%(filename)s:%(lineno)d][%(levelname)s] %(message)s",
            }
        },
        "handlers": {
            "console": {
                "level": log_level,
                "class": "logging.StreamHandler",
                "formatter": "standard",
                "filters": [LogContentFilter()],
            },
        },
        "root": {
            "handlers": ["console"],
            "level": log_level,
        },
    }


def setup_logging() -> None:
    # Uvicorn sets --log-level on uvicorn.error before loading the app.
    log_level = os.getenv("LOG_LEVEL", "").upper() or logging.getLogger("uvicorn.error").level or logging.INFO
    logging.config.dictConfig(build_logging_config(log_level))


def unify_uvicorn_logging() -> None:
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        if name == "uvicorn.access" and not target.handlers and not target.propagate:
            continue  # Keep --no-access-log working.
        target.handlers.clear()
        target.setLevel(logging.NOTSET)
        target.propagate = True


def redact_data(data: Any) -> Any:
    """Hide secret fields without changing the original data."""
    if isinstance(data, dict):
        return {key: "***" if is_sensitive_field(key) else redact_data(value) for key, value in data.items()}
    if isinstance(data, list):
        return [redact_data(value) for value in data]
    if isinstance(data, tuple):
        return tuple(redact_data(value) for value in data)
    return data


class _NoWrapStrPrinter(PrettyPrinter):
    """Pretty-print containers without splitting string or bytes literals across lines."""

    _dispatch: ClassVar[dict[Any, Any]] = {
        key: fn
        for key, fn in PrettyPrinter._dispatch.items()
        if key not in {str.__repr__, bytes.__repr__, bytearray.__repr__}
    }


_PRETTY_PRINTER = _NoWrapStrPrinter(indent=2, sort_dicts=False)


def pretty_data(data: Any) -> str:
    return data if isinstance(data, str) else _PRETTY_PRINTER.pformat(data)


def _query_params_dict(request: Request) -> dict[str, str | list[str]]:
    grouped: dict[str, str | list[str]] = {}
    for key, value in request.query_params.multi_items():
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = value
        elif isinstance(existing, list):
            existing.append(value)
        else:
            grouped[key] = [existing, value]
    return grouped


async def log_request(request: Request) -> None:
    """Add to a route when needed: dependencies=[Depends(log_request)]."""
    if not logger.isEnabledFor(logging.INFO):
        return

    method, path = request.method, request.url.path
    if request.query_params:
        logger.info("%s %s query: %s", method, path, pretty_data(redact_data(_query_params_dict(request))))

    content_length = request.headers.get("content-length")
    if method not in {"POST", "PUT", "PATCH"} or content_length == "0":
        return

    media_type = request.headers.get("content-type", "").partition(";")[0].lower().strip()
    is_json = media_type == "application/json" or (
        media_type.startswith("application/") and media_type.endswith("+json")
    )
    if not is_json:
        if media_type or content_length or "transfer-encoding" in request.headers:
            logger.info("%s %s body (non-JSON)", method, path)
        return

    raw_body = await request.body()
    if not raw_body:
        return
    if len(raw_body) > MAX_LOG_BODY_BYTES:
        logger.info("%s %s body (%d bytes, omitted)", method, path, len(raw_body))
        return
    try:
        body = await request.json()
    except json.JSONDecodeError, UnicodeDecodeError:
        logger.info("%s %s body (non-JSON)", method, path)
        return
    logger.info("%s %s body: %s", method, path, pretty_data(redact_data(body)))
