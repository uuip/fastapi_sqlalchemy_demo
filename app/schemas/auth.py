from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

USERNAME_MAX_LENGTH = 64
PASSWORD_MAX_LENGTH = 128


class LoginRequest(BaseModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=USERNAME_MAX_LENGTH)]
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
