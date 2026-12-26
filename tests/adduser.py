"""Create a sample account in a database already migrated by Alembic."""

import asyncio
from getpass import getpass

from pydantic import ValidationError

from app.core.db import engine, session_factory
from app.core.exceptions import ApiException
from app.schemas.auth import LoginRequest
from app.services.user import create_user


async def main(credentials: LoginRequest) -> None:
    try:
        async with session_factory.begin() as session:
            user = await create_user(session, **credentials.model_dump())
        print(f"Created account {user.id}")
    except ApiException as exc:
        raise SystemExit(exc.msg) from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        credentials = LoginRequest(username=input("Username: "), password=getpass("Password: "))
    except ValidationError as exc:
        error = exc.errors()[0]
        raise SystemExit(f"{error['loc'][0]}: {error['msg']}") from None
    asyncio.run(main(credentials))
