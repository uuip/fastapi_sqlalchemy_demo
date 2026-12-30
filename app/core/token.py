from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.config import settings
from app.schemas.auth import Token

ALGORITHM = "HS256"


def create_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> Token:
    to_encode = data.copy()
    if expires_delta is not None:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(days=settings.jwt_expire_days)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=ALGORITHM)
    return Token(access_token=encoded_jwt)


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
