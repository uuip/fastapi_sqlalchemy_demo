from datetime import datetime
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def to_shanghai(value: datetime) -> datetime:
    """Treat datetimes without a time zone as Shanghai time, and convert others to Shanghai time."""
    if value.utcoffset() is None:
        return value.replace(tzinfo=SHANGHAI_TZ)
    return value.astimezone(SHANGHAI_TZ)
