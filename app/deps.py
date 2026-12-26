"""FastAPI dependency type aliases shared across routes.

- ``SessionDep``: async database session (rolls back on error; routes commit).
- ``UserDep``: use ``dependencies=[UserDep]`` for authentication only or ``user: UserDep`` to access the user.
- ``CursorPageDep`` / ``OffsetPageDep``: bind pagination query models via ``Query()``.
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
