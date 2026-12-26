"""Auto-create the target database and schema if they don't exist.

The demo runs on PostgreSQL. The standalone MySQL branch requires PyMySQL.
Can be run as a standalone script: python -m migrations.ensure_db
"""

import logging
import re
import sys

from sqlalchemy import URL, create_engine, make_url, text
from sqlalchemy.schema import CreateSchema

logger = logging.getLogger(__name__)
SUPPORTED_BACKENDS = frozenset({"postgresql", "mysql"})


def _sync_url(url: str) -> URL:
    parsed = make_url(url)
    if parsed.drivername.startswith("postgres"):
        return parsed.set(drivername="postgresql+psycopg")
    if parsed.drivername.startswith("mysql"):
        return parsed.set(drivername="mysql+pymysql")
    return parsed


def _schema_name(url: URL) -> str | None:
    options = url.normalized_query.get("options", ())
    paths = [name for option in options for name in re.findall(r"search_path\s*=\s*(\S*)", option, re.I)]
    if not paths:
        return None
    if len(paths) != 1 or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9$]{0,62}", paths[0]):
        raise ValueError("search_path must specify one unquoted PostgreSQL schema")
    return paths[0].lower()


def ensure_sync_driver(url: str) -> str:
    """Convert async PostgreSQL/MySQL URLs to sync drivers and validate PostgreSQL search_path."""
    parsed = _sync_url(url)
    backend = parsed.get_backend_name()
    if backend == "postgresql":
        _schema_name(parsed)
    if backend in SUPPORTED_BACKENDS:
        return parsed.render_as_string(hide_password=False)
    return url


def _ensure_database(url: URL) -> None:
    db_name = url.database
    backend = url.get_backend_name()
    if backend == "mysql":
        maintenance_url = url.set(database="")
        query = "SELECT 1 FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME = :db"
        suffix = " CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    elif backend == "postgresql":
        maintenance_url = url.set(database="postgres").difference_update_query(["options"])
        query = "SELECT 1 FROM pg_database WHERE datname = :db"
        suffix = ""
    else:
        raise ValueError(f"Unsupported database backend for ensure_db: {backend}")

    engine = create_engine(maintenance_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            if conn.scalar(text(query), {"db": db_name}):
                logger.info("Database already exists: %s", db_name)
            else:
                name = conn.dialect.identifier_preparer.quote_identifier(db_name)
                conn.exec_driver_sql(f"CREATE DATABASE {name}{suffix}")
                logger.info("Created database: %s", db_name)
    finally:
        engine.dispose()


def _ensure_schema(url: URL, schema: str) -> None:
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(CreateSchema(schema, if_not_exists=True))
            logger.info("PostgreSQL schema ensured: %s", schema)
    finally:
        engine.dispose()


def ensure_database_and_schema(db_url: str) -> None:
    url = _sync_url(db_url)
    backend = url.get_backend_name()
    if backend not in SUPPORTED_BACKENDS:
        raise ValueError(f"Unsupported database backend for ensure_db: {backend}")
    if not url.database:
        return

    schema = _schema_name(url) if backend == "postgresql" else None
    _ensure_database(url)
    if schema:
        _ensure_schema(url, schema)


if __name__ == "__main__":
    from app.db_config import DatabaseSettings

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        ensure_database_and_schema(DatabaseSettings().db_url)
    except Exception as e:
        logger.error("Failed to ensure database: %s", e)
        sys.exit(1)
