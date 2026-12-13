from pydantic import MISSING, BaseModel, ConfigDict, Field

from app.schemas.auth import PASSWORD_MAX_LENGTH, USERNAME_MAX_LENGTH


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=USERNAME_MAX_LENGTH)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    energy: int = 0


class UserUpdate(BaseModel):
    username: str = Field(min_length=1, max_length=USERNAME_MAX_LENGTH)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    energy: int


class UserPatch(BaseModel):
    # Pydantic omits its own MISSING sentinel from dumps. A new sentinel("MISSING") is a different object.
    # These fields allow omission but reject explicit JSON null.
    username: str | MISSING = Field(default=MISSING, min_length=1, max_length=USERNAME_MAX_LENGTH)
    password: str | MISSING = Field(default=MISSING, min_length=1, max_length=PASSWORD_MAX_LENGTH)
    energy: int | MISSING = MISSING


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    energy: int
