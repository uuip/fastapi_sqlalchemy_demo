import pytest

from app.config import Settings, database_connect_args


@pytest.mark.parametrize(
    "raw",
    [
        "postgresql+psycopg://user:password@localhost/db",
        "postgresql+psycopg://user:p%40ss@localhost/db?options=-c%20timezone%3DAsia%2FTokyo",
        "mysql+pymysql://user:p%40ss@localhost/db?init_command=SET%20time_zone%3D%27%2B09%3A00%27",
        "sqlite:///./test.db?z=%2f&a=1",
        "invalid-timezone-url",
    ],
)
def test_db_url_preserved_verbatim(raw):
    assert Settings(db_url=raw, secret_key="secret", _env_file=None).db_url == raw


def test_jwt_expire_days_default(monkeypatch):
    monkeypatch.delenv("JWT_EXPIRE_DAYS", raising=False)
    s = Settings(db_url="postgresql://u:p@localhost/db", secret_key="s", _env_file=None)
    assert s.jwt_expire_days == 30


def test_database_connect_args_sets_shanghai_timezone_for_postgresql():
    args = database_connect_args("postgresql+psycopg://u:p@localhost/db?options=-c%20search_path%3Dteam")
    assert args == {"options": "-c search_path=team -c timezone=Asia/Shanghai"}
    assert database_connect_args("sqlite:///./test.db") == {}
