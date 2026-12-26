from datetime import datetime
from typing import Literal, Self

from pydantic import MISSING, BaseModel, ConfigDict, Field, NonNegativeInt, model_validator

BOOK_NO_MAX_LENGTH = 64
TITLE_MAX_LENGTH = 128

type BookSort = Literal[
    "id",
    "-id",
    "book_no",
    "-book_no",
    "title",
    "-title",
    "pages",
    "-pages",
    "created_at",
    "-created_at",
    "updated_at",
    "-updated_at",
]


class BookUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    book_no: str = Field(min_length=1, max_length=BOOK_NO_MAX_LENGTH)
    title: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    pages: NonNegativeInt


class BookCreate(BookUpdate):
    pages: NonNegativeInt = 0


class BookPatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    # Pydantic omits its own MISSING sentinel from dumps. A new sentinel("MISSING") is a different object.
    # These fields allow omission but reject explicit JSON null.
    book_no: str | MISSING = Field(default=MISSING, min_length=1, max_length=BOOK_NO_MAX_LENGTH)
    title: str | MISSING = Field(default=MISSING, min_length=1, max_length=TITLE_MAX_LENGTH)
    pages: NonNegativeInt | MISSING = MISSING


class BookListFilter(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    q: str | None = Field(
        default=None,
        min_length=1,
        max_length=TITLE_MAX_LENGTH,
        description="Case-insensitive substring match against book_no or title",
    )
    book_no: str | None = Field(default=None, min_length=1, max_length=BOOK_NO_MAX_LENGTH)
    min_pages: NonNegativeInt | None = None
    max_pages: NonNegativeInt | None = None
    sort: BookSort = "id"

    @model_validator(mode="after")
    def validate_pages_range(self) -> Self:
        if self.min_pages is not None and self.max_pages is not None and self.min_pages > self.max_pages:
            raise ValueError("min_pages must be less than or equal to max_pages")
        return self


class BookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    book_no: str
    title: str
    pages: int
    created_at: datetime
    updated_at: datetime
