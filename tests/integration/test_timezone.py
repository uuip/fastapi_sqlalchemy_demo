from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import database_connect_args
from app.models import User
from tests.integration.helpers import create_user


async def test_timestamp_columns_reject_naive_writes(db_session):
    db_session.add(User(username="no-zone", password="unused", created_at=datetime(2026, 1, 1)))
    with pytest.raises(StatementError) as error:
        await db_session.flush()

    assert isinstance(error.value.orig, ValueError)
    assert "timezone" in str(error.value.orig)


async def test_connection_overrides_timezone_without_losing_other_options(async_engine):
    options = "-c timezone=America/Los_Angeles -c search_path=pg_catalog -c statement_timeout=3000"
    url = async_engine.url.update_query_dict({"options": options})
    engine = create_async_engine(url, connect_args=database_connect_args(url))
    probe = text(
        "SELECT current_schema(), current_setting('statement_timeout'), current_setting('TimeZone'), CURRENT_TIMESTAMP"
    )
    try:
        async with engine.connect() as first, engine.connect() as second:
            for connection in (first, second):
                await connection.execute(text("SELECT 1"))
                await connection.rollback()
                row = (await connection.execute(probe)).one()
                assert row[:3] == ("pg_catalog", "3s", "Asia/Shanghai")
                assert row[3].utcoffset() == timedelta(hours=8)
        assert engine.url == url
    finally:
        await engine.dispose()


async def test_account_round_trip_preserves_instants_across_timezones(db_session, client):
    account = await create_user(db_session, username="cross-year", energy=10)
    assert account.created_at.utcoffset() == account.updated_at.utcoffset() == timedelta(hours=8)

    await db_session.execute(text("SET LOCAL TIME ZONE 'America/Los_Angeles'"))
    account.created_at = datetime.fromisoformat("2025-12-31T11:30:00-05:00")
    account.updated_at = datetime(2025, 12, 31, 17, 45, tzinfo=UTC)
    await db_session.flush()
    stored = await db_session.execute(
        text("""SELECT created_at AT TIME ZONE 'UTC', updated_at AT TIME ZONE 'UTC' FROM "user" WHERE id = :id"""),
        {"id": account.id},
    )
    assert stored.one() == (datetime(2025, 12, 31, 16, 30), datetime(2025, 12, 31, 17, 45))

    await db_session.refresh(account)
    assert account.created_at.isoformat() == "2026-01-01T00:30:00+08:00"
    assert account.updated_at.isoformat() == "2026-01-01T01:45:00+08:00"

    detail = await client.get(f"/account/{account.id}")
    page = await client.get("/account/q", params={"energy": 1})
    assert detail.status_code == page.status_code == 200
    data = detail.json()["data"]
    assert page.json()["data"] == [data]
    assert data["created_at"] == "2026-01-01T00:30:00+08:00"
    assert data["updated_at"] == "2026-01-01T01:45:00+08:00"
    assert data["created_year"] == 2026

    account.energy += 1
    await db_session.flush()
    await db_session.refresh(account)
    assert account.created_at.isoformat() == data["created_at"]
    assert account.updated_at.utcoffset() == timedelta(hours=8)
    assert account.updated_at == await db_session.scalar(text("SELECT CURRENT_TIMESTAMP(0)"))
