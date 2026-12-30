import asyncio
import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, select

from app.core.password import hash_password_sync, verify_password_sync
from app.models import Book, User
from migrations.ensure_db import ensure_sync_driver


@pytest.mark.parametrize("provide_test_url", [False, True])
async def test_integration_suite_rejects_the_application_database(async_engine, provide_test_url):
    application_url = async_engine.url.render_as_string(hide_password=False)

    def verify():
        engine = create_engine(ensure_sync_driver(application_url))
        try:
            with engine.begin() as connection:
                # Commit this row before starting the subprocess, so DROP TABLE is not blocked by locks.
                connection.execute(
                    User.__table__.insert().values(
                        username="isolation-sentinel", password=hash_password_sync("sentinel-password")
                    )
                )
            env = os.environ.copy()
            env["DB_URL"] = application_url
            if provide_test_url:
                env["TEST_DB_URL"] = application_url
            else:
                env.pop("TEST_DB_URL", None)
            process = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/integration/test_health.py", "-o", "addopts=", "-q"],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            assert process.returncode != 0
            assert "TEST_DB_URL" in process.stdout + process.stderr
            with engine.connect() as connection:
                password = connection.scalar(select(User.password).where(User.username == "isolation-sentinel"))
                assert password is not None
                assert verify_password_sync("sentinel-password", password)
        finally:
            with engine.begin() as connection:
                connection.execute(User.__table__.delete().where(User.username == "isolation-sentinel"))
            engine.dispose()

    await asyncio.to_thread(verify)


async def test_uncommitted_request_is_rolled_back(authorized_client, db_session, monkeypatch):
    from app.services import book as book_service

    original = book_service.create_book

    async def omit_commit(session, **fields):
        async def no_commit():
            pass

        monkeypatch.setattr(session, "commit", no_commit)
        return await original(session, **fields)

    monkeypatch.setattr(book_service, "create_book", omit_commit)
    response = await authorized_client.post("/books", json={"book_no": "not-committed", "title": "example"})
    assert response.status_code == 201
    book_id = response.json()["id"]
    assert await db_session.scalar(select(Book.id).where(Book.id == book_id)) is None
    assert (await authorized_client.get(f"/books/{book_id}")).status_code == 404


async def test_admin_view_uses_the_test_connection(client, db_session, admin_views):
    async with admin_views.UserAdmin.session_maker() as session:
        assert session.bind is db_session.bind
        assert session.autoflush is False
        assert db_session.autoflush is True
