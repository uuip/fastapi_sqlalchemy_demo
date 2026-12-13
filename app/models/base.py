from datetime import datetime
from typing import ClassVar

from sqlalchemy import TypeDecorator
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase

from app.core.timezone import SHANGHAI_TZ, to_shanghai


class ShanghaiTimestamp(TypeDecorator[datetime]):
    impl = TIMESTAMP(timezone=True, precision=0)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("A timezone-aware datetime is required for database writes")
        return value.astimezone(SHANGHAI_TZ)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return to_shanghai(value) if value is not None else None


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {datetime: ShanghaiTimestamp}
