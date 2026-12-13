import pytest

from migrations.ensure_db import ensure_database_and_schema, ensure_sync_driver


def test_ensure_sync_driver_rewrites_supported_drivers_and_preserves_others():
    assert ensure_sync_driver("postgresql+asyncpg://u:p@localhost/db") == "postgresql+psycopg://u:p@localhost/db"
    assert ensure_sync_driver("mysql+aiomysql://u:p@localhost/db") == "mysql+pymysql://u:p@localhost/db"
    assert ensure_sync_driver("sqlite:///./test.db") == "sqlite:///./test.db"


@pytest.mark.parametrize(
    "options",
    [
        "-c search_path=a,b",
        "-c search_path=a -c search_path=b",
        '-c search_path="quoted"',
    ],
)
def test_ensure_sync_driver_rejects_invalid_postgres_search_path(options):
    url = f"postgresql+psycopg://u:p@localhost/db?options={options}"
    with pytest.raises(ValueError, match="search_path"):
        ensure_sync_driver(url)


def test_ensure_database_and_schema_rejects_unsupported_backend():
    with pytest.raises(ValueError, match="Unsupported database backend"):
        ensure_database_and_schema("sqlite:///./test.db")
