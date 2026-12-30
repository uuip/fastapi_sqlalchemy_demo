from fastapi import APIRouter

from .auth import token_api
from .book import book_api
from .book_rest import books_api
from .demos import demo_router

api_router = APIRouter()
api_router.include_router(book_api)
api_router.include_router(token_api)
api_router.include_router(books_api)
api_router.include_router(demo_router)

__all__ = ["api_router"]
