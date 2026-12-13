from datetime import datetime

from pydantic import BaseModel, ConfigDict, computed_field

from app.schemas.user import UserOut


class AccountSchema(UserOut):
    model_config = ConfigDict(val_temporal_unit="seconds")

    updated_at: datetime
    created_at: datetime

    @computed_field
    @property
    def created_year(self) -> int:
        return self.created_at.year


class AccountUpdate(BaseModel):
    id: int
    energy: int


class AccountCreated(BaseModel):
    id: int


class AccountUpdated(BaseModel):
    id: int
    operator: str
