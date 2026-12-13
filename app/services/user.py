import secrets
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.password import hash_password
from app.models import User
from app.schemas.account import AccountSchema
from app.schemas.pagination import CursorPage, CursorPagination, OffsetPage, OffsetPagination
from app.schemas.user import UserOut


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


async def create_user(
    s: AsyncSession,
    *,
    username: str,
    password: str,
    energy: int,
) -> User:
    user = User(username=username, password=await hash_password(password), energy=energy)
    s.add(user)
    await s.flush()
    return user


async def update_user(
    s: AsyncSession,
    *,
    user_id: int,
    fields: Mapping[str, Any],
) -> User | None:
    user = await get_user(s, user_id=user_id)
    if user is None:
        return None
    for name, value in fields.items():
        if name == "password":
            value = await hash_password(value)
        setattr(user, name, value)
    await s.flush()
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
