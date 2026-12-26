from collections.abc import Mapping
from typing import Any

from fastapi import status
from psycopg.errors import UniqueViolation
from sqlalchemy import Select, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApiException
from app.core.pagination import cursor_page, offset_page
from app.models import Book
from app.schemas.book import BookListFilter, BookSort
from app.schemas.pagination import CursorPage, CursorPagination, OffsetPage, OffsetPagination

BOOK_NOT_FOUND_MSG = "Book not found"
BOOK_NO_CONFLICT_MSG = "Book number already exists"
UPDATABLE_BOOK_FIELDS = frozenset({"book_no", "title", "pages"})
BOOK_SORT_COLUMNS = {
    "id": Book.id,
    "book_no": Book.book_no,
    "title": Book.title,
    "pages": Book.pages,
    "created_at": Book.created_at,
    "updated_at": Book.updated_at,
}


def _order_by_sort(sort: BookSort) -> tuple[Any, ...]:
    descending = sort.startswith("-")
    column = BOOK_SORT_COLUMNS[sort.removeprefix("-")]
    primary = column.desc() if descending else column.asc()
    if column is Book.id:
        return (primary,)
    tie_breaker = Book.id.desc() if descending else Book.id.asc()
    return (primary, tie_breaker)


def build_books_query(filters: BookListFilter) -> Select[tuple[Book]]:
    query = select(Book)
    if filters.book_no is not None:
        query = query.where(Book.book_no == filters.book_no)
    if filters.q is not None:
        query = query.where(
            or_(
                Book.book_no.icontains(filters.q, autoescape=True),
                Book.title.icontains(filters.q, autoescape=True),
            )
        )
    if filters.min_pages is not None:
        query = query.where(Book.pages >= filters.min_pages)
    if filters.max_pages is not None:
        query = query.where(Book.pages <= filters.max_pages)
    return query.order_by(*_order_by_sort(filters.sort))


async def list_books(
    s: AsyncSession,
    *,
    pagination: OffsetPagination,
    filters: BookListFilter,
) -> OffsetPage:
    return await offset_page(s, build_books_query(filters), pagination)


async def query_books(
    s: AsyncSession,
    *,
    pages: int,
    pagination: CursorPagination,
) -> CursorPage:
    query = select(Book).where(Book.pages >= pages)
    return await cursor_page(s, query, pagination, cursor_column=Book.id)


async def get_book(s: AsyncSession, *, book_id: int) -> Book:
    book = await s.get(Book, book_id)
    if book is None:
        raise ApiException(BOOK_NOT_FOUND_MSG, status_code=status.HTTP_404_NOT_FOUND)
    return book


def is_duplicate_book_no(exc: IntegrityError) -> bool:
    return (
        isinstance(exc.orig, UniqueViolation)
        and exc.orig.diag.table_name == Book.__tablename__
        and exc.orig.diag.constraint_name == "book_book_no_key"
    )


async def _flush_book(s: AsyncSession) -> None:
    try:
        await s.flush()
    except IntegrityError as exc:
        if is_duplicate_book_no(exc):
            raise ApiException(BOOK_NO_CONFLICT_MSG, status_code=status.HTTP_409_CONFLICT) from exc
        raise


async def create_book(
    s: AsyncSession,
    *,
    book_no: str,
    title: str,
    pages: int,
) -> Book:
    book = Book(book_no=book_no, title=title, pages=pages)
    s.add(book)
    await _flush_book(s)
    return book


async def update_book(
    s: AsyncSession,
    *,
    book_id: int,
    fields: Mapping[str, Any],
) -> Book:
    unknown = fields.keys() - UPDATABLE_BOOK_FIELDS
    if unknown:
        raise ValueError(f"Unsupported book fields: {', '.join(sorted(unknown))}")
    book = await get_book(s, book_id=book_id)
    if not fields:
        return book
    for name, value in fields.items():
        setattr(book, name, value)
    await _flush_book(s)
    return book


async def delete_book(s: AsyncSession, *, book_id: int) -> None:
    book = await get_book(s, book_id=book_id)
    await s.delete(book)
    await s.flush()
