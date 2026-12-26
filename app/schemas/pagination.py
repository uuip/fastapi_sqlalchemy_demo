from typing import Annotated

from pydantic import BaseModel, Field, NonNegativeInt

PageSize = Annotated[int, Field(ge=1, le=200, description="Items per page")]


class CursorPagination(BaseModel):
    cursor: NonNegativeInt | None = Field(default=None, description="Last ID of the previous page")
    size: PageSize = 10


class OffsetPagination(BaseModel):
    page: int = Field(default=1, ge=1)
    size: PageSize = 10

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


class CursorPage[T](BaseModel):
    size: PageSize
    next_cursor: int | None
    has_more: bool
    data: list[T]


class OffsetPage[T](BaseModel):
    page: int
    size: PageSize
    total: int | None = Field(default=None, ge=0)
    data: list[T]
