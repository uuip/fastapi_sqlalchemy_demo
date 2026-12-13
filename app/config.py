from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url

from app.core.timezone import SHANGHAI_TZ

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
_env_file = BASE_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_env_file, extra="ignore")

    db_url: str = Field(description="Database connection string")
    secret_key: str = Field(description="Secret key for JWT tokens (generate with: openssl rand -hex 32)")
    jwt_expire_days: int = Field(30, description="JWT token expiration in days")
    openapi_url: str | None = Field("/openapi.json", description="OpenAPI schema URL, set empty to disable docs")


def database_connect_args(db_url: str | URL) -> dict[str, str]:
    url = make_url(db_url)
    if url.get_backend_name() != "postgresql":
        return {}
    # Set the timezone at startup so a rollback cannot undo it.
    options = url.normalized_query.get("options", ())
    return {"options": " ".join((*options, f"-c timezone={SHANGHAI_TZ.key}"))}


settings = Settings()
