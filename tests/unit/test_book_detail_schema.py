from datetime import UTC, datetime, timedelta

import pytest

from app.schemas.book_detail import BookDetail


class BookObject:
    id = 1
    book_no = "A"
    title = "The Odyssey"
    updated_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    created_at = datetime(2026, 1, 1, 3, 4, 5, tzinfo=UTC)
    pages = 123


def test_book_schema_validates_from_object_attributes():
    schema = BookDetail.model_validate(BookObject())

    assert schema.id == 1
    assert schema.book_no == "A"
    assert schema.title == "The Odyssey"
    assert schema.pages == 123


def test_book_schema_transforms_timestamp_ints():
    schema = BookDetail.model_validate(
        {
            "id": 1,
            "book_no": "A",
            "title": "The Odyssey",
            "updated_at": 1767225600,
            "created_at": 1767225600,
            "pages": 123,
        }
    )

    assert schema.created_at == schema.updated_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert schema.created_at.utcoffset() == schema.updated_at.utcoffset() == timedelta(0)
    assert schema.model_dump(mode="json")["created_at"] == "2026-01-01T00:00:00Z"


def test_book_schema_preserves_utc_from_object_attributes():
    schema = BookDetail.model_validate(BookObject())

    assert isinstance(schema.model_dump()["created_at"], datetime)
    data = schema.model_dump(mode="json")

    assert data["created_at"] == "2026-01-01T03:04:05Z"
    assert data["updated_at"] == "2026-01-02T03:04:05Z"
    assert data["created_year"] == 2026


@pytest.mark.parametrize(
    ("value", "expected", "year"),
    [
        (datetime(2026, 1, 1, 0, 30), "2026-01-01T00:30:00", 2026),
        ("2026-01-01T00:30:00", "2026-01-01T00:30:00", 2026),
        ("2026-01-01T00:30:00+08:00", "2026-01-01T00:30:00+08:00", 2026),
        ("2025-12-31T16:30:00Z", "2025-12-31T16:30:00+00:00", 2025),
        ("2025-12-31T11:30:00-05:00", "2025-12-31T11:30:00-05:00", 2025),
    ],
)
def test_book_schema_preserves_input_timezone_and_year(value, expected, year):
    book = BookDetail(id=1, book_no="A", title="The Odyssey", pages=0, created_at=value, updated_at=value)
    assert book.created_at.isoformat() == book.updated_at.isoformat() == expected
    assert book.created_year == year
