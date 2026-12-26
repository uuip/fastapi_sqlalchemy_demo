from typing import Any

from pydantic import Field, field_validator

from app.db_config import DatabaseSettings


class Settings(DatabaseSettings):
    pool_size: int = Field(10, ge=1)
    max_overflow: int = Field(5, ge=0)
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])
    secret_key: str = Field(description="Secret key for JWT tokens (generate with: openssl rand -hex 32)")
    jwt_expire_days: int = Field(30, gt=0, description="JWT token expiration in days")
    openapi_url: str | None = Field("/openapi.json", description="OpenAPI schema URL, set empty to disable docs")

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped.encode()) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 bytes")
        return stripped

    @field_validator("openapi_url", mode="before")
    @classmethod
    def normalize_openapi_url(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


settings = Settings()
