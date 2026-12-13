import os
import subprocess
import sys

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import MetaData, NullPool, Table, create_engine, make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import database_connect_args
from app.core import db
from app.main import api, app
from app.models import Base
from migrations.ensure_db import ensure_sync_driver
from tests.integration.helpers import create_user, login

test_db_url = os.environ.get("TEST_DB_URL")
if not test_db_url:
    raise pytest.UsageError("TEST_DB_URL must explicitly name an independent PostgreSQL test database")
url = make_url(test_db_url)
if not url.database or url.database == db.engine.url.database:
    raise pytest.UsageError("TEST_DB_URL must name a different database from DB_URL")


@pytest.fixture(scope="session")
async def async_engine():
    engine = create_async_engine(url, connect_args=database_connect_args(url), poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(async_engine, monkeypatch):
    async with async_engine.connect() as connection:
        transaction = await connection.begin()
        factory = async_sessionmaker(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        # SQLAdmin opens its own sessions outside FastAPI's dependency system.
        monkeypatch.setattr(db, "session_factory", factory)
        async with factory() as session:
            # Share the identity map so endpoint updates reach objects held by the test.
            async def override_session():
                try:
                    yield session
                except Exception:
                    await session.rollback()
                    raise

            monkeypatch.setitem(api.dependency_overrides, db.async_session, override_session)
            yield session
        await transaction.rollback()


@pytest.fixture
async def client(db_session):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def authorized_client(client, db_session):
    await create_user(db_session, username="fixture-operator")
    token = await login(client, username="fixture-operator")
    client.headers["Authorization"] = f"Bearer {token}"
    yield client


@pytest.fixture(scope="session", autouse=True)
def prepare_database():
    engine = create_engine(ensure_sync_driver(url.render_as_string(hide_password=False)), poolclass=NullPool)
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        Table("alembic_version", MetaData()).drop(connection, checkfirst=True)
    engine.dispose()
    env = os.environ | {"DB_URL": url.render_as_string(hide_password=False)}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
    yield
