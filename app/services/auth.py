from typing import Any

from fastapi import status
from jwt import PyJWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApiException
from app.core.password import verify_password
from app.core.token import create_token, decode_token
from app.models import User
from app.schemas.auth import Token

# Precomputed with the same Argon2 parameters as real passwords.
DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$pkdkz7HnkOHLUERK8vrLtw$DPPUkOv3m+EEGq1OAVthaP9LJxx236PGS5rQ2zubpu4"


def credentials_exception(msg: str = "Could not validate credentials") -> ApiException:
    return ApiException(
        msg=msg,
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def login_user(s: AsyncSession, *, username: str, password: str) -> Token:
    auth_exception = credentials_exception("Incorrect username or password")
    user = await s.scalar(select(User).where(User.username == username))
    valid = await verify_password(password, user.password if user else DUMMY_HASH)
    if not user or not valid:
        raise auth_exception

    return create_token(data={"id": user.id})


async def authenticate_token(s: AsyncSession, token: str) -> User:
    auth_exception = credentials_exception()
    try:
        payload: dict[str, Any] = decode_token(token)
        user_id = payload.get("id")
        if not isinstance(user_id, int) or isinstance(user_id, bool):
            raise auth_exception
    except PyJWTError:
        raise auth_exception from None

    user = await s.get(User, user_id)
    if user is None:
        raise auth_exception
    return user
