from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.schemas.pagination import CursorPage, CursorPagination, OffsetPage, OffsetPagination


async def list_users(s: AsyncSession, *, pagination: OffsetPagination) -> OffsetPage[User]:
    qs = select(User).order_by(User.id)
    return await OffsetPage.create(s, qs, pagination)


async def query_users(
    s: AsyncSession,
    *,
    energy: int,
    pagination: CursorPagination,
) -> CursorPage[User]:
    qs = select(User).where(User.energy >= energy).order_by(User.id)
    return await CursorPage.create(s, qs, pagination, cursor_column=User.id)


async def get_user(s: AsyncSession, *, user_id: int) -> User | None:
    return await s.get(User, user_id)


async def create_user(
    s: AsyncSession,
    *,
    username: str,
    password: str,
    energy: int,
) -> User:
    user = User(username=username, password=password, energy=energy)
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
        password="password",
        energy=333,
    )
