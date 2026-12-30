from fastapi import status
from jwt import PyJWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApiException
from app.core.password import verify_password
from app.core.token import create_token, decode_token
from app.models import User
from app.schemas.auth import Token

# Built ahead of time with the same Argon2 settings as real passwords, to stop timing attacks.
DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$pkdkz7HnkOHLUERK8vrLtw$DPPUkOv3m+EEGq1OAVthaP9LJxx236PGS5rQ2zubpu4"


def credentials_exception(msg: str = "Could not validate credentials") -> ApiException:
    return ApiException(
        msg=msg,
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def login_user(s: AsyncSession, *, username: str, password: str) -> Token:
    user = await s.scalar(select(User).where(User.username == username))
    valid = await verify_password(password, user.password if user else DUMMY_HASH)
    if not user or not valid:
        raise credentials_exception("Incorrect username or password")

    return create_token(data={"id": user.id})


async def authenticate_token(s: AsyncSession, token: str) -> User:
    try:
        user_id = decode_token(token).get("id")
    except PyJWTError:
        raise credentials_exception() from None
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        raise credentials_exception()

    user = await s.get(User, user_id)
    if user is None:
        raise credentials_exception()
    return user
