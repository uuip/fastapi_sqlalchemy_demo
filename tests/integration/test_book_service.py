import pytest
from sqlalchemy import select

from app.core.exceptions import ApiException
from app.models import Book
from app.schemas.book import BookListFilter
from app.schemas.pagination import CursorPagination, OffsetPagination
from app.services import book as book_service


async def test_book_services_return_page_data_without_http_envelopes(db_session):
    book = await book_service.create_book(db_session, book_no="page", title="Book", pages=10)

    offset = await book_service.list_books(db_session, pagination=OffsetPagination(), filters=BookListFilter())
    cursor = await book_service.query_books(db_session, pages=10, pagination=CursorPagination())

    assert offset.model_dump() == {"page": 1, "size": 10, "total": None, "data": [book]}
    assert cursor.model_dump() == {"size": 10, "next_cursor": None, "has_more": False, "data": [book]}


async def test_create_read_update_book_through_crud_entrypoints(db_session):
    created = await book_service.create_book(
        db_session,
        book_no="service-book",
        title="First Edition",
        pages=10,
    )

    assert created.id is not None
    assert created.book_no == "service-book"
    assert created.pages == 10

    read = await book_service.get_book(db_session, book_id=created.id)

    assert read == created

    replaced = await book_service.update_book(
        db_session,
        book_id=created.id,
        fields={"book_no": "service-book-replaced", "title": "Revised Edition", "pages": 20},
    )

    assert replaced == created
    assert replaced.book_no == "service-book-replaced"
    assert replaced.pages == 20
    assert replaced.title == "Revised Edition"

    patched = await book_service.update_book(
        db_session,
        book_id=created.id,
        fields={"pages": 30},
    )

    assert patched == created
    assert patched.book_no == "service-book-replaced"
    assert patched.pages == 30

    stored = await db_session.scalar(select(Book).where(Book.id == created.id))
    assert stored == created


async def test_missing_book_raises_not_found_across_crud_entrypoints(db_session):
    with pytest.raises(ApiException, match="Book not found") as get_exc:
        await book_service.get_book(db_session, book_id=999999)
    assert get_exc.value.status_code == 404

    with pytest.raises(ApiException, match="Book not found") as update_exc:
        await book_service.update_book(
            db_session,
            book_id=999999,
            fields={"pages": 30},
        )
    assert update_exc.value.status_code == 404

    with pytest.raises(ApiException, match="Book not found") as delete_exc:
        await book_service.delete_book(db_session, book_id=999999)
    assert delete_exc.value.status_code == 404


async def test_update_book_with_empty_fields_is_a_noop(db_session):
    created = await book_service.create_book(db_session, book_no="noop-book", title="First Edition", pages=10)

    result = await book_service.update_book(db_session, book_id=created.id, fields={})

    assert result == created
    assert result.book_no == "noop-book"
    assert result.pages == 10


async def test_create_book_flushes_without_owning_transaction(db_session, monkeypatch):
    calls = {"commit": 0}
    real_commit = db_session.commit

    async def count_commit():
        calls["commit"] += 1
        await real_commit()

    monkeypatch.setattr(db_session, "commit", count_commit)

    book = await book_service.create_book(
        db_session,
        book_no="deferred-book",
        title="First Edition",
        pages=10,
    )

    assert book.id is not None
    assert calls["commit"] == 0
