from fastapi import APIRouter, Depends
from pydantic import NonNegativeInt, PositiveInt

from app.core.logging import log_request
from app.deps import CursorPageDep, SessionDep, UserDep
from app.schemas.book import BookCreate
from app.schemas.book_detail import BookCreated, BookDetail, BookPageUpdate, BookUpdated
from app.schemas.pagination import CursorPage
from app.schemas.response import BEARER_RESPONSES, BOOK_NO_CONFLICT, BOOK_NOT_FOUND, DB_RESPONSES, Rsp
from app.services import book as book_service

book_api = APIRouter(prefix="/book", tags=["Books (wrapped responses)"], responses=DB_RESPONSES)


@book_api.get(
    "/q",
    response_model=Rsp[CursorPage[BookDetail]],
    dependencies=[Depends(log_request)],
    summary="Query books by minimum page count (cursor pagination)",
)
async def query_books(pages: NonNegativeInt, s: SessionDep, pagination: CursorPageDep):
    return Rsp(data=await book_service.query_books(s, pages=pages, pagination=pagination))


@book_api.get(
    "/{id}",
    response_model=Rsp[BookDetail],
    responses=BOOK_NOT_FOUND,
    summary="Get book",
)
async def get_book(id: PositiveInt, s: SessionDep):
    return Rsp(data=await book_service.get_book(s, book_id=id))


@book_api.post(
    "/update",
    responses=BEARER_RESPONSES | BOOK_NOT_FOUND,
    summary="Update book",
)
async def update_book(item: BookPageUpdate, s: SessionDep, user: UserDep) -> Rsp[BookUpdated]:
    await book_service.update_book(s, book_id=item.id, fields={"pages": item.pages})
    await s.commit()
    return Rsp(data=BookUpdated(id=item.id, operator=user.username))


@book_api.post(
    "/add",
    dependencies=[UserDep],
    responses=BEARER_RESPONSES | BOOK_NO_CONFLICT,
    summary="Add book",
)
async def add_book(body: BookCreate, s: SessionDep) -> Rsp[BookCreated]:
    book = await book_service.create_book(s, **body.model_dump())
    await s.commit()
    return Rsp(data=BookCreated(id=book.id))
