import logging
import re
from datetime import datetime
from typing import Any

from app.core.timezone import SHANGHAI_TZ


class LogContentFilter(logging.Filter):
    """Shorten token= values of 8+ characters and base64 images in log message text."""

    _token_re = re.compile(r"(token=)[^&\s\"']{8,}")
    _b64_re = re.compile(r"(data:image/[^;]+;base64,)\s*([A-Za-z0-9+/=]{5})[A-Za-z0-9+/=]+")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        truncated_message = message
        if "token=" in truncated_message:
            truncated_message = self._token_re.sub(r"\1...", truncated_message)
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
