from httpx import AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.password import hash_password
from app.models import Book, User


async def create_user(
    db_session: AsyncSession,
    *,
    username: str,
    password: str = "password",
    age: int = 100,
) -> User:
    statement = insert(User).values(username=username, password=await hash_password(password), age=age).returning(User)
    created = await db_session.scalar(statement)
    await db_session.commit()
    return created


async def create_book(
    db_session: AsyncSession,
    *,
    book_no: str,
    title: str = "Sample book",
    pages: int = 100,
) -> Book:
    statement = insert(Book).values(book_no=book_no, title=title, pages=pages).returning(Book)
    created = await db_session.scalar(statement)
    await db_session.commit()
    return created


async def login(client: AsyncClient, *, username: str, password: str = "password") -> str:
    response = await client.post("/token", json={"username": username, "password": password})
    assert response.status_code == 200
    return response.json()["data"]["access_token"]
