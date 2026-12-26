import json
import logging
import logging.config
import os
import re
from datetime import datetime
from pprint import pformat
from typing import Any
from urllib.parse import unquote_plus

from fastapi import Request

from app.core.timezone import SHANGHAI_TZ

logger = logging.getLogger(__name__)

MAX_LOG_BODY_BYTES = 64 * 1024
SENSITIVE_FIELDS = frozenset({"password", "token", "access_token", "refresh_token", "secret_key", "authorization"})


class LogContentFilter(logging.Filter):
    """Mask sensitive query parameters and shorten base64 images."""

    _param_re = re.compile(r"""(?P<prefix>^|[?&\s])(?P<key>[^?&=\s"']+)=[^&\s"']+""")

    @staticmethod
    def _mask(match: re.Match[str]) -> str:
        if unquote_plus(match["key"]).casefold() in SENSITIVE_FIELDS:
            return f"{match['prefix']}{match['key']}=..."
        return match[0]

    _b64_re = re.compile(r"(data:image/[^;]+;base64,)\s*([A-Za-z0-9+/=]{5})[A-Za-z0-9+/=]+")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        truncated_message = message
        if "=" in message:
            truncated_message = self._param_re.sub(self._mask, message)
        if "data:image/" in truncated_message:
            truncated_message = self._b64_re.sub(r"\1\2...", truncated_message)
        if truncated_message != message:
            record.msg = truncated_message
            record.args = ()
        return True


class TZFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        ct = datetime.fromtimestamp(record.created, tz=SHANGHAI_TZ)
        return ct.isoformat(timespec="milliseconds")


def build_logging_config(log_level: int | str) -> dict[str, Any]:
    return {
        "version": 1,
        "disable_existing_loggers": False,  # Keep third-party loggers active.
        "formatters": {
            "standard": {
                "()": TZFormatter,
                "fmt": "[%(asctime)s][%(name)s:%(filename)s:%(lineno)d][%(levelname)s] %(message)s",
            }
        },
        "filters": {
            "truncate_content": {
                "()": LogContentFilter,
            },
        },
        "handlers": {
            "console": {
                "level": log_level,
                "class": "logging.StreamHandler",
                "formatter": "standard",
                "filters": ["truncate_content"],
            },
        },
        "root": {
            "handlers": ["console"],
            "level": log_level,
        },
    }


def setup_logging(*, level: int | str | None = None) -> bool:
    """Configure root logging with TZFormatter and LogContentFilter.

    Returns False if an embedding application already installed root handlers.
    """
    root = logging.getLogger()
    if root.handlers:
        for handler in root.handlers:
            if not any(isinstance(f, LogContentFilter) for f in handler.filters):
                handler.addFilter(LogContentFilter())
        return False

    log_level = level or (os.getenv("LOG_LEVEL") or "").upper() or logging.INFO
    logging.config.dictConfig(build_logging_config(log_level))
    return True


def unify_uvicorn_logging() -> None:
    """Route Uvicorn loggers through root while respecting --log-level and --no-access-log."""
    if "uvicorn" not in logging.Logger.manager.loggerDict:
        return

    # Uvicorn applies --log-level to uvicorn.error before importing the application.
    error_level = logging.getLogger("uvicorn.error").level
    if not os.getenv("LOG_LEVEL") and error_level:
        root = logging.getLogger()
        root.setLevel(error_level)
        for handler in root.handlers:
            handler.setLevel(error_level)

    # Uvicorn implements --no-access-log by removing handlers and stopping propagation.
    access = logging.getLogger("uvicorn.access")
    access_disabled = not access.handlers and not access.propagate
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        target.handlers.clear()
        target.setLevel(logging.NOTSET)
        target.propagate = True
    if access_disabled:
        access.propagate = False


def redact_data(data: Any) -> Any:
    """Mask sensitive fields in structured request and validation data before formatting."""
    if isinstance(data, dict):
        return {
            key: "***" if str(key).casefold() in SENSITIVE_FIELDS else redact_data(value) for key, value in data.items()
        }
    if isinstance(data, list):
        return [redact_data(value) for value in data]
    return data


def pretty_data(data: Any) -> str:
    return data if isinstance(data, str) else pformat(data, indent=2, sort_dicts=False)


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
    """Opt in per route with dependencies=[Depends(log_request)]."""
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
