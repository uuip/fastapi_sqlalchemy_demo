from datetime import datetime
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def to_shanghai(value: datetime) -> datetime:
    """Interpret naive datetimes as Shanghai time and preserve the instant of aware datetimes."""
    if value.utcoffset() is None:
        return value.replace(tzinfo=SHANGHAI_TZ)
    return value.astimezone(SHANGHAI_TZ)
