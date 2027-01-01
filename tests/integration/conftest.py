import os
import subprocess
import sys
from functools import partial
from importlib.util import find_spec

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import MetaData, NullPool, Table, create_engine, make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import db
from app.db_config import DatabaseSettings, database_connect_args
from app.factory import create_app, wrap_cors
from app.models import Base
from migrations.ensure_db import ensure_sync_driver
from tests.integration.helpers import create_user, login


class ApplicationDatabase(DatabaseSettings):
    db_url: str | None = None


test_db_url = os.environ.get("TEST_DB_URL")
if not test_db_url:
    raise pytest.UsageError("TEST_DB_URL must explicitly name an independent PostgreSQL test database")
url = make_url(test_db_url)
application_url = ApplicationDatabase().db_url
if (
    url.get_backend_name() != "postgresql"
    or not url.database
    or (application_url and url.database == make_url(application_url).database)
):
    raise pytest.UsageError("TEST_DB_URL must name a different database from DB_URL")


@pytest.fixture(scope="session")
async def async_engine():
    engine = create_async_engine(url, connect_args=database_connect_args(url), poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture(autouse=True)
def isolate_database(async_engine, monkeypatch, test_settings):
    test_settings.db_url = test_db_url
    monkeypatch.setattr(db, "engine", async_engine)
    monkeypatch.setattr(db, "session_factory", async_sessionmaker(async_engine, expire_on_commit=False))


@pytest.fixture
async def db_session(async_engine, monkeypatch):
    # Every session (test, requests, admin) shares this connection; closing it rolls back the outer transaction.
    async with async_engine.connect() as connection:
        await connection.begin()
        factory = async_sessionmaker(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        monkeypatch.setattr(db, "session_factory", factory)
        async with factory() as session:
            yield session


@pytest.fixture
def app(db_session, monkeypatch):
    if find_spec("sqladmin") and find_spec("app.admin"):
        from app import admin

        # SQLAdmin sets its own autoflush option on the given session maker.
        factory = async_sessionmaker(db_session.bind, join_transaction_mode="create_savepoint")
        monkeypatch.setattr(admin, "Admin", partial(admin.Admin, session_maker=factory))
    return wrap_cors(create_app())


@pytest.fixture
async def client(app):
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
