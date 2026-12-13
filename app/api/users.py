from fastapi import APIRouter, status

from app.core.exceptions import ApiException
from app.deps import OffsetPageDep, SessionDep
from app.schemas.pagination import OffsetPage
from app.schemas.response import DB_RESPONSES, error_response
from app.schemas.user import UserCreate, UserOut, UserPatch, UserUpdate
from app.services import user as user_service

users_api = APIRouter(
    prefix="/users",
    tags=["Users CRUD"],
    responses=DB_RESPONSES | error_response(404, "User not found"),
)


@users_api.get("", response_model=OffsetPage[UserOut], summary="List users")
async def list_users(s: SessionDep, pagination: OffsetPageDep):
    return await user_service.list_users(s, pagination=pagination)


@users_api.get("/{user_id}", response_model=UserOut, summary="Get user")
async def get_user(user_id: int, s: SessionDep):
    user = await user_service.get_user(s, user_id=user_id)
    if user is None:
        raise ApiException("User not found", status_code=status.HTTP_404_NOT_FOUND)
    return user


@users_api.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="Create user")
async def create_user(body: UserCreate, s: SessionDep):
    user = await user_service.create_user(s, **body.model_dump())
    await s.commit()
    return user


@users_api.put("/{user_id}", response_model=UserOut, summary="Replace user")
async def replace_user(user_id: int, body: UserUpdate, s: SessionDep):
    user = await user_service.update_user(s, user_id=user_id, fields=body.model_dump())
    if user is None:
        raise ApiException("User not found", status_code=status.HTTP_404_NOT_FOUND)
    await s.commit()
    return user


@users_api.patch("/{user_id}", response_model=UserOut, summary="Partial update user")
async def patch_user(user_id: int, body: UserPatch, s: SessionDep):
    user = await user_service.update_user(s, user_id=user_id, fields=body.model_dump(exclude_unset=True))
    if user is None:
        raise ApiException("User not found", status_code=status.HTTP_404_NOT_FOUND)
    await s.commit()
    return user


@users_api.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete user")
async def delete_user(user_id: int, s: SessionDep):
    deleted = await user_service.delete_user(s, user_id=user_id)
    if not deleted:
        raise ApiException("User not found", status_code=status.HTTP_404_NOT_FOUND)
    await s.commit()
    return None
