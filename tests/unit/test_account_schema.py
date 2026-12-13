from datetime import UTC, datetime, timedelta

import pytest

from app.schemas.account import AccountSchema


class AccountObject:
    id = 1
    username = "alice"
    password = "hashed-password"
    updated_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    created_at = datetime(2026, 1, 1, 3, 4, 5, tzinfo=UTC)
    energy = 123


def test_account_schema_validates_from_object_attributes():
    schema = AccountSchema.model_validate(AccountObject())

    assert schema.id == 1
    assert schema.username == "alice"
    assert schema.energy == 123


def test_account_schema_transforms_timestamp_ints():
    schema = AccountSchema.model_validate(
        {
            "id": 1,
            "username": "alice",
            "password": "hashed-password",
            "updated_at": 1767225600,
            "created_at": 1767225600,
            "energy": 123,
        }
    )

    assert schema.created_at == schema.updated_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert schema.created_at.utcoffset() == schema.updated_at.utcoffset() == timedelta(0)
    assert schema.model_dump(mode="json")["created_at"] == "2026-01-01T00:00:00Z"


def test_account_schema_preserves_utc_from_object_attributes():
    schema = AccountSchema.model_validate(AccountObject())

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
def test_account_schema_preserves_input_timezone_and_year(value, expected, year):
    account = AccountSchema(id=1, username="alice", energy=0, created_at=value, updated_at=value)
    assert account.created_at.isoformat() == account.updated_at.isoformat() == expected
    assert account.created_year == year
