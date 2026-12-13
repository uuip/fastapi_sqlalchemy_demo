from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.exceptions import ApiException
from app.core.logging import log_request
from app.deps import CursorPageDep, SessionDep, UserDep
from app.schemas.account import AccountCreated, AccountSchema, AccountUpdate, AccountUpdated
from app.schemas.pagination import CursorPage
from app.schemas.response import Rsp, default_router_responses, error_response, openapi_error_example
from app.services import user as user_service

account_api = APIRouter(
    prefix="/account",
    dependencies=[],
    tags=["管理账户"],
    responses=default_router_responses()
    | {
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "Database operation failed"
        ),
    },
)


@account_api.get(
    "/q",
    response_model=CursorPage[AccountSchema],
    dependencies=[Depends(log_request)],
    responses={status.HTTP_400_BAD_REQUEST: error_response(status.HTTP_400_BAD_REQUEST, "demo error")},
    summary="条件查询（游标分页）",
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
    response_model_by_alias=False,
    responses={status.HTTP_404_NOT_FOUND: error_response(status.HTTP_404_NOT_FOUND, "Account not found")},
    summary="查询单个账户",
)
async def get_account(id: int, s: SessionDep):
    account = await user_service.get_user(s, user_id=id)
    if account is None:
        raise ApiException("Account not found", status_code=status.HTTP_404_NOT_FOUND)
    return Rsp(account)


@account_api.post(
    "/update",
    response_model=Rsp[AccountUpdated],
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            status.HTTP_401_UNAUTHORIZED,
            "Could not validate credentials",
            examples={
                "missing_credentials": {
                    "summary": "Missing credentials",
                    "value": openapi_error_example(status.HTTP_401_UNAUTHORIZED, "Not authenticated"),
                },
                "invalid_credentials": {
                    "summary": "Invalid credentials",
                    "value": openapi_error_example(status.HTTP_401_UNAUTHORIZED, "Could not validate credentials"),
                },
            },
        ),
        status.HTTP_404_NOT_FOUND: error_response(status.HTTP_404_NOT_FOUND, "Account not found"),
    },
    summary="更新单个",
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
