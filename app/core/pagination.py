from sqlalchemy import Column, Select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.schemas.pagination import CursorPage, CursorPagination, OffsetPage, OffsetPagination


async def _page_rows(s: AsyncSession, qs: Select):
    result = await s.execute(qs)
    return result.scalars().all() if len(result.keys()) == 1 else result.all()


async def cursor_page(
    s: AsyncSession,
    qs: Select,
    pagination: CursorPagination,
    *,
    cursor_column: InstrumentedAttribute[int] | Column[int],
) -> CursorPage:
    """Replace existing ordering with ascending order on a unique, non-null integer column in the result."""
    size = pagination.size
    if pagination.cursor is not None:
        qs = qs.where(cursor_column > pagination.cursor)
    rows = await _page_rows(s, qs.order_by(None).order_by(cursor_column).limit(size + 1))
    has_more = len(rows) > size
    data = rows[:size]
    next_cursor = None
    if has_more:
        last = data[-1]
        next_cursor = last if isinstance(last, int) else getattr(last, cursor_column.key)
    return CursorPage(size=size, next_cursor=next_cursor, has_more=has_more, data=data)


async def offset_page(s: AsyncSession, qs: Select, pagination: OffsetPagination) -> OffsetPage:
    """A null total means the count query was skipped."""
    total = None
    # from sqlalchemy import func, select
    # count_query = select(func.count()).select_from(qs.order_by(None).subquery())
    # total = (await s.execute(count_query)).scalar_one()

    data = await _page_rows(s, qs.limit(pagination.size).offset(pagination.offset))
    return OffsetPage(page=pagination.page, size=pagination.size, total=total, data=data)
