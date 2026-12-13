import secrets
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from fastapi import status
from psycopg.errors import UniqueViolation
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApiException
from app.core.password import hash_password
from app.models import User
from app.schemas.account import AccountSchema
from app.schemas.pagination import CursorPage, CursorPagination, OffsetPage, OffsetPagination
from app.schemas.user import UserOut

UPDATABLE_USER_FIELDS = frozenset({"username", "password", "energy"})


async def list_users(s: AsyncSession, *, pagination: OffsetPagination) -> OffsetPage[UserOut]:
    query = select(User.id, User.username, User.energy).order_by(User.id)
    return await OffsetPage[UserOut].create(s, query, pagination)


async def query_users(
    s: AsyncSession,
    *,
    energy: int,
    pagination: CursorPagination,
) -> CursorPage[AccountSchema]:
    query = select(User.id, User.username, User.energy, User.created_at, User.updated_at).where(User.energy >= energy)
    return await CursorPage[AccountSchema].create(s, query, pagination, cursor_column=User.id)


async def get_user(s: AsyncSession, *, user_id: int) -> User | None:
    return await s.get(User, user_id)


def is_duplicate_username(exc: IntegrityError) -> bool:
    return (
        isinstance(exc.orig, UniqueViolation)
        and exc.orig.diag.table_name == User.__tablename__
        and exc.orig.diag.constraint_name == "user_username_key"
    )


async def _flush_user(s: AsyncSession) -> None:
    try:
        await s.flush()
    except IntegrityError as exc:
        if is_duplicate_username(exc):
            raise ApiException("Username already exists", status_code=status.HTTP_409_CONFLICT) from exc
        raise


async def create_user(
    s: AsyncSession,
    *,
    username: str,
    password: str,
    energy: int,
) -> User:
    user = User(username=username, password=await hash_password(password), energy=energy)
    s.add(user)
    await _flush_user(s)
    return user


async def update_user(
    s: AsyncSession,
    *,
    user_id: int,
    fields: Mapping[str, Any],
) -> User | None:
    unknown = fields.keys() - UPDATABLE_USER_FIELDS
    if unknown:
        raise ValueError(f"Unsupported user fields: {', '.join(sorted(unknown))}")
    user = await get_user(s, user_id=user_id)
    if user is None or not fields:
        return user
    for name, value in fields.items():
        if name == "password":
            value = await hash_password(value)
        setattr(user, name, value)
    await _flush_user(s)
    return user


async def delete_user(s: AsyncSession, *, user_id: int) -> bool:
    user = await get_user(s, user_id=user_id)
    if user is None:
        return False
    await s.delete(user)
    await s.flush()
    return True


async def create_random_user(s: AsyncSession) -> User:
    return await create_user(
        s,
        username=f"demo-{uuid4().hex}",
        password=secrets.token_urlsafe(24),
        energy=333,
    )
