from typing import Annotated, Self

from pydantic import BaseModel, Field
from sqlalchemy import Column, Select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

PageSize = Annotated[int, Field(ge=1, le=200, description="Items per page")]


class CursorPagination(BaseModel):
    cursor: int | None = Field(default=None, description="Last ID of the previous page")
    size: PageSize = 10


class OffsetPagination(BaseModel):
    page: int = Field(default=1, ge=1)
    size: PageSize = 10

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


class CursorPage[T](BaseModel):
    code: int = 200
    size: PageSize
    next_cursor: int | None
    has_more: bool
    data: list[T]

    @classmethod
    async def create(
        cls,
        s: AsyncSession,
        qs: Select,
        pagination: CursorPagination,
        *,
        cursor_column: InstrumentedAttribute[int] | Column[int],
    ) -> Self:
        """Replace existing ordering with ascending order on a unique, non-null integer column in the result."""
        size = pagination.size
        if pagination.cursor is not None:
            qs = qs.where(cursor_column > pagination.cursor)
        result = await s.execute(qs.order_by(None).order_by(cursor_column).limit(size + 1))
        rows = result.scalars().all() if len(result.keys()) == 1 else result.all()
        has_more = len(rows) > size
        data = rows[:size]
        next_cursor = None
        if has_more:
            last = data[-1]
            next_cursor = last if isinstance(last, int) else getattr(last, cursor_column.key)
        return cls(size=size, next_cursor=next_cursor, has_more=has_more, data=data)


class OffsetPage[T](BaseModel):
    code: int = 200
    page: int
    size: PageSize
    total: int | None = Field(default=None, ge=0)
    data: list[T]

    @classmethod
    async def create(cls, s: AsyncSession, qs: Select, pagination: OffsetPagination) -> Self:
        """A null total means the count query was skipped."""
        total = None
        # from sqlalchemy import func, select
        # count_query = select(func.count()).select_from(qs.order_by(None).subquery())
        # total = (await s.execute(count_query)).scalar_one()

        result = await s.execute(qs.limit(pagination.size).offset(pagination.offset))
        data = result.scalars().all() if len(result.keys()) == 1 else result.all()
        return cls(page=pagination.page, size=pagination.size, total=total, data=data)
