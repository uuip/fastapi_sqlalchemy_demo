from fastapi import FastAPI
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request
from wtforms import Form, IntegerField, PasswordField, StringField
from wtforms.validators import InputRequired, Length, Optional

from app.config import settings
from app.core import db
from app.core.exceptions import ApiException
from app.core.password import hash_password
from app.models import User
from app.schemas.auth import PASSWORD_MAX_LENGTH, USERNAME_MAX_LENGTH
from app.services.auth import authenticate_token, login_user
from app.services.user import is_duplicate_username


class AdminAuth(AuthenticationBackend):
    async def login(self, request: Request) -> bool:
        form = await request.form()
        username = form.get("username")
        password = form.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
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
                await authenticate_token(s, token)
        except ApiException:
            return False
        return True


class UserForm(Form):
    username = StringField(validators=[InputRequired(), Length(max=USERNAME_MAX_LENGTH)])
    password = PasswordField(
        validators=[Optional(strip_whitespace=False), Length(max=PASSWORD_MAX_LENGTH)],
        description="Required for new accounts. Leave blank when editing to keep the current password.",
    )
    energy = IntegerField(default=0, validators=[InputRequired()])


class UserAdmin(ModelView, model=User):
    form = UserForm
    column_list = [User.id, User.username]  # noqa: RUF012
    column_details_exclude_list = [User.password]  # noqa: RUF012
    column_searchable_list = [User.username]  # noqa: RUF012

    async def on_model_change(self, data: dict, model: User, is_created: bool, request: Request) -> None:
        password = data.get("password")
        if is_created and not password:
            raise ValueError("Password is required")
        if not password or password == model.password:
            data.pop("password", None)
        else:
            data["password"] = await hash_password(password)

    async def insert_model(self, request: Request, data: dict) -> User:
        try:
            return await super().insert_model(request, data)
        except IntegrityError as exc:
            if is_duplicate_username(exc):
                raise ValueError("Username already exists") from None
            raise

    async def update_model(self, request: Request, pk: str, data: dict) -> User:
        try:
            return await super().update_model(request, pk, data)
        except IntegrityError as exc:
            if is_duplicate_username(exc):
                raise ValueError("Username already exists") from None
            raise


def register_admin(app: FastAPI) -> None:
    admin = Admin(app, db.engine, authentication_backend=AdminAuth(secret_key=settings.secret_key))
    admin.add_view(UserAdmin)
