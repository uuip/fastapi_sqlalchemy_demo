"""Shared FastAPI dependency types for routes.

- ``SessionDep``: async database session (rolls back on error; routes call commit).
- ``UserDep``: use ``dependencies=[UserDep]`` to only check login, or ``user: UserDep`` to get the user.
- ``CursorPageDep`` / ``OffsetPageDep``: bind page query models with ``Query()``.
"""

from typing import Annotated

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import async_session
from app.models import User
from app.schemas.pagination import CursorPagination, OffsetPagination
from app.services.auth import authenticate_token

type SessionDep = Annotated[AsyncSession, Depends(async_session)]
type TokenDep = Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]
type CursorPageDep = Annotated[CursorPagination, Query()]
type OffsetPageDep = Annotated[OffsetPagination, Query()]


async def authenticate(s: SessionDep, token: TokenDep) -> User:
    return await authenticate_token(s, token.credentials)


type UserDep = Annotated[User, Depends(authenticate)]
