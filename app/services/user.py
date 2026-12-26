from fastapi import status
from psycopg.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApiException
from app.core.password import hash_password
from app.models import User


def is_duplicate_username(exc: IntegrityError) -> bool:
    return (
        isinstance(exc.orig, UniqueViolation)
        and exc.orig.diag.table_name == User.__tablename__
        and exc.orig.diag.constraint_name == "user_username_key"
    )


async def create_user(
    s: AsyncSession,
    *,
    username: str,
    password: str,
    age: int = 0,
) -> User:
    user = User(username=username, password=await hash_password(password), age=age)
    s.add(user)
    try:
        await s.flush()
    except IntegrityError as exc:
        if is_duplicate_username(exc):
            raise ApiException("Username already exists", status_code=status.HTTP_409_CONFLICT) from exc
        raise
    return user
