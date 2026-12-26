from pydantic import BaseModel, ConfigDict, NonNegativeInt, PositiveInt, computed_field

from app.schemas.book import BookOut


class BookDetail(BookOut):
    model_config = ConfigDict(val_temporal_unit="seconds")

    @computed_field
    @property
    def created_year(self) -> int:
        return self.created_at.year


class BookPageUpdate(BaseModel):
    id: PositiveInt
    pages: NonNegativeInt


class BookCreated(BaseModel):
    id: int


class BookUpdated(BaseModel):
    id: int
    operator: str
