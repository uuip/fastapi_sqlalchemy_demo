from pathlib import Path

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url

from app.core.timezone import SHANGHAI_TZ

BASE_DIR = Path(__file__).resolve().parent.parent


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore", hide_input_in_errors=True)

    db_url: str = Field(description="Database connection string")

    @computed_field
    @property
    def async_db_url(self) -> str:
        url = make_url(self.db_url)
        if url.drivername in {"postgresql", "postgres"}:
            return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
        return self.db_url


def database_connect_args(db_url: str | URL) -> dict[str, str]:
    url = make_url(db_url)
    if url.get_backend_name() != "postgresql":
        return {}
    # Set the time zone when connecting, so a rollback cannot reset it.
    options = url.normalized_query.get("options", ())
    return {"options": " ".join((*options, f"-c timezone={SHANGHAI_TZ.key}"))}
