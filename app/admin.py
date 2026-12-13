from fastapi import FastAPI
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request

from app.config import settings
from app.core import db
from app.core.exceptions import ApiException
from app.models import User
from app.services.auth import authenticate_token, login_user


class AdminAuth(AuthenticationBackend):
    async def login(self, request: Request) -> bool:
        form = await request.form()
        username = form.get("username")
        password = form.get("password")
        if not username or not password:
            return False
        try:
            async with db.session_factory() as s:
                token = await login_user(s, username=username, password=password)
        except ApiException:
            return False
        request.session.update({"token": token.access_token})
        return True

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        token = request.session.get("token")
        if not token:
            return False
        try:
            async with db.session_factory() as s:
                user = await authenticate_token(s, token)
        except ApiException:
            return False
        return user is not None


class UserAdmin(ModelView, model=User):
    column_list = [User.id, User.username]  # noqa: RUF012
    column_searchable_list = [User.username]  # noqa: RUF012


def register_admin(app: FastAPI) -> None:
    admin = Admin(app, db.engine, authentication_backend=AdminAuth(secret_key=settings.secret_key))
    admin.add_view(UserAdmin)
