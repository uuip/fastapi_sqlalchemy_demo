from fastapi import FastAPI
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request

from app.config import settings
from app.core import db
from app.core.exceptions import ApiException
from app.core.password import hash_password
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

    async def on_model_change(self, data: dict, model: User, is_created: bool, request: Request) -> None:
        password = data.get("password")
        if is_created and not password:
            raise ValueError("Password is required")
        if not password or password == model.password:
            data.pop("password", None)
        else:
            data["password"] = await hash_password(password)


def register_admin(app: FastAPI) -> None:
    admin = Admin(app, db.engine, authentication_backend=AdminAuth(secret_key=settings.secret_key))
    admin.add_view(UserAdmin)
