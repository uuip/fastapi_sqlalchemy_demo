from dataclasses import dataclass

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.core.exceptions import ApiException
from app.schemas.book import BookCreate, BookListFilter, BookPatch, BookUpdate
from app.services import book as book_service


@dataclass
class BookStub:
    id: int
    book_no: str
    title: str
    pages: int


class FakeSession:
    def __init__(self, book: BookStub | None):
        self.book = book
        self.flushes = 0
        self.deleted: list[BookStub] = []

    async def get(self, model, ident):
        return self.book if self.book and self.book.id == ident else None

    async def delete(self, obj):
        self.deleted.append(obj)

    async def flush(self):
        self.flushes += 1


async def test_update_book_rejects_disallowed_fields_before_touching_session():
    session = FakeSession(BookStub(id=1, book_no="A", title="The Odyssey", pages=10))

    with pytest.raises(ValueError, match="id"):
        await book_service.update_book(session, book_id=1, fields={"id": 999})

    assert session.flushes == 0
    assert session.book.id == 1


async def test_update_book_with_empty_fields_skips_flush():
    book = BookStub(id=1, book_no="A", title="The Odyssey", pages=10)
    session = FakeSession(book)

    result = await book_service.update_book(session, book_id=1, fields={})

    assert result is book
    assert session.flushes == 0


async def test_book_crud_raises_not_found_when_missing():
    session = FakeSession(None)

    with pytest.raises(ApiException, match="Book not found") as get_exc:
        await book_service.get_book(session, book_id=1)
    assert get_exc.value.status_code == 404

    with pytest.raises(ApiException, match="Book not found") as update_exc:
        await book_service.update_book(session, book_id=1, fields={"pages": 10})
    assert update_exc.value.status_code == 404

    with pytest.raises(ApiException, match="Book not found") as delete_exc:
        await book_service.delete_book(session, book_id=1)
    assert delete_exc.value.status_code == 404


async def test_book_crud_succeeds_for_existing_book():
    book = BookStub(id=1, book_no="A", title="The Odyssey", pages=10)
    session = FakeSession(book)

    assert await book_service.get_book(session, book_id=1) is book
    assert await book_service.update_book(session, book_id=1, fields={"pages": 25}) is book
    assert book.pages == 25
    await book_service.delete_book(session, book_id=1)
    assert session.deleted == [book]
    assert session.flushes == 2


def test_default_book_query_lists_all_books_in_id_order():
    query = book_service.build_books_query(BookListFilter())
    sql = str(query.compile(dialect=postgresql.dialect()))
    assert "WHERE" not in sql
    assert sql.endswith("ORDER BY book.id ASC")


def test_build_books_query_applies_filters_escaping_and_tie_breaker_sort():
    filters = BookListFilter(q="50%_off", book_no="B-1", min_pages=10, max_pages=100, sort="-pages")
    compiled = str(
        book_service.build_books_query(filters).compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )

    assert "book.book_no = 'B-1'" in compiled
    assert "ILIKE" in compiled
    assert "ESCAPE '/'" in compiled
    assert "book.pages >= 10" in compiled
    assert "book.pages <= 100" in compiled
    assert "ORDER BY book.pages DESC, book.id DESC" in compiled


def test_book_input_schemas_strip_whitespace_and_enforce_non_negative_pages():
    created = BookCreate(book_no="  B001  ", title="  The Odyssey  ", pages=0)
    assert created.book_no == "B001"
    assert created.title == "The Odyssey"

    patched = BookPatch(title="  Revised  ")
    assert patched.model_dump() == {"title": "Revised"}
    assert BookPatch().model_dump() == {}
    assert BookPatch(pages=0).model_dump() == {"pages": 0}

    for bad_cls, payload in [
        (BookCreate, {"book_no": "   ", "title": "Valid"}),
        (BookCreate, {"book_no": "B001", "title": "Valid", "pages": -1}),
        (BookUpdate, {"book_no": "B001", "title": "   ", "pages": 1}),
        (BookUpdate, {"book_no": "B001", "title": "Valid", "pages": -5}),
        (BookPatch, {"book_no": "   "}),
        (BookPatch, {"pages": -1}),
        (BookListFilter, {"q": "   "}),
        (BookListFilter, {"min_pages": 50, "max_pages": 10}),
        (BookListFilter, {"sort": "invalid"}),
    ]:
        with pytest.raises(ValidationError):
            bad_cls.model_validate(payload)
