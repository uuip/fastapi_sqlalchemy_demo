from fastapi import APIRouter

from app.deps import SessionDep
from app.schemas.auth import LoginRequest, Token
from app.schemas.response import DB_RESPONSES, Rsp, error_response
from app.services.auth import login_user

token_api = APIRouter(
    prefix="/token",
    tags=["Token Management"],
    responses=DB_RESPONSES | error_response(401, "Incorrect username or password"),
)


@token_api.post(
    "",
    response_model=Rsp[Token],
    summary="Login and get access token",
    description="Authenticate with username and password to receive a JWT token",
)
async def login(s: SessionDep, credentials: LoginRequest) -> Rsp[Token]:
    return Rsp(await login_user(s, username=credentials.username, password=credentials.password))
