from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.exceptions import ApiException
from app.core.logging import log_request
from app.deps import CursorPageDep, SessionDep, UserDep
from app.schemas.account import AccountCreated, AccountSchema, AccountUpdate, AccountUpdated
from app.schemas.pagination import CursorPage
from app.schemas.response import BEARER_RESPONSES, DB_RESPONSES, Rsp, error_response
from app.services import user as user_service

account_api = APIRouter(prefix="/account", tags=["Accounts"], responses=DB_RESPONSES)
ACCOUNT_NOT_FOUND = error_response(404, "Account not found")


@account_api.get(
    "/q",
    response_model=CursorPage[AccountSchema],
    dependencies=[Depends(log_request)],
    responses=error_response(400, "demo error"),
    summary="Query accounts (cursor pagination)",
)
async def query_accounts(
    energy: Annotated[int, Query(ge=0, description="Pass 0 to demonstrate a business error (400).")],
    s: SessionDep,
    pagination: CursorPageDep,
):
    if energy == 0:
        raise ApiException("demo error")
    return await user_service.query_users(s, energy=energy, pagination=pagination)


@account_api.get(
    "/{id}",
    response_model=Rsp[AccountSchema],
    responses=ACCOUNT_NOT_FOUND,
    summary="Get account",
)
async def get_account(id: int, s: SessionDep):
    account = await user_service.get_user(s, user_id=id)
    if account is None:
        raise ApiException("Account not found", status_code=status.HTTP_404_NOT_FOUND)
    return Rsp(account)


@account_api.post(
    "/update",
    response_model=Rsp[AccountUpdated],
    responses=BEARER_RESPONSES | ACCOUNT_NOT_FOUND,
    summary="Update account",
)
async def update_account(item: AccountUpdate, s: SessionDep, user: UserDep):
    account = await user_service.update_user(s, user_id=item.id, fields={"energy": item.energy})
    if account is None:
        raise ApiException("Account not found", status_code=status.HTTP_404_NOT_FOUND)
    await s.commit()
    return Rsp({"id": item.id, "operator": user.username})


@account_api.post("/add", response_model=Rsp[AccountCreated], summary="Add random account")
async def add_account(s: SessionDep):
    account = await user_service.create_random_user(s)
    await s.commit()
    return Rsp({"id": account.id})
