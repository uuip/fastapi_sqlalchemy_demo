from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status
from pydantic import PositiveInt

from app.deps import OffsetPageDep, SessionDep, UserDep
from app.schemas.book import BookCreate, BookListFilter, BookOut, BookPatch, BookUpdate
from app.schemas.pagination import OffsetPage
from app.schemas.response import BEARER_RESPONSES, DB_RESPONSES, error_response
from app.services import book as book_service

type BookListFilterDep = Annotated[BookListFilter, Query()]

books_api = APIRouter(
    prefix="/books",
    tags=["Books CRUD"],
    responses=DB_RESPONSES,
)

BOOK_NOT_FOUND = error_response(404, book_service.BOOK_NOT_FOUND_MSG)
BOOK_NO_CONFLICT = error_response(409, book_service.BOOK_NO_CONFLICT_MSG)
BOOK_CREATED_HEADERS = {
    201: {
        "headers": {
            "Location": {
                "description": "Canonical URL of the created book",
                "schema": {"type": "string", "format": "uri"},
            }
        }
    }
}


@books_api.get("", response_model=OffsetPage[BookOut], summary="List books")
async def list_books(s: SessionDep, pagination: OffsetPageDep, filters: BookListFilterDep):
    return await book_service.list_books(s, pagination=pagination, filters=filters)


@books_api.get(
    "/{book_id}",
    name="get_book_resource",
    response_model=BookOut,
    responses=BOOK_NOT_FOUND,
    summary="Get book",
)
async def get_book(book_id: PositiveInt, s: SessionDep):
    return await book_service.get_book(s, book_id=book_id)


@books_api.post(
    "",
    response_model=BookOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[UserDep],
    responses=BOOK_CREATED_HEADERS | BEARER_RESPONSES | BOOK_NO_CONFLICT,
    summary="Create book",
)
async def create_book(body: BookCreate, request: Request, response: Response, s: SessionDep):
    book = await book_service.create_book(s, **body.model_dump())
    await s.commit()
    response.headers["Location"] = str(request.url_for("get_book_resource", book_id=book.id))
    return book


@books_api.put(
    "/{book_id}",
    response_model=BookOut,
    dependencies=[UserDep],
    responses=BEARER_RESPONSES | BOOK_NOT_FOUND | BOOK_NO_CONFLICT,
    summary="Replace book",
)
async def replace_book(book_id: PositiveInt, body: BookUpdate, s: SessionDep):
    book = await book_service.update_book(s, book_id=book_id, fields=body.model_dump())
    await s.commit()
    return book


@books_api.patch(
    "/{book_id}",
    response_model=BookOut,
    dependencies=[UserDep],
    responses=BEARER_RESPONSES | BOOK_NOT_FOUND | BOOK_NO_CONFLICT,
    summary="Partial update book",
)
async def patch_book(book_id: PositiveInt, body: BookPatch, s: SessionDep):
    book = await book_service.update_book(s, book_id=book_id, fields=body.model_dump())
    await s.commit()
    return book


@books_api.delete(
    "/{book_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[UserDep],
    responses=BEARER_RESPONSES | BOOK_NOT_FOUND,
    summary="Delete book",
)
async def delete_book(book_id: PositiveInt, s: SessionDep) -> None:
    await book_service.delete_book(s, book_id=book_id)
    await s.commit()
