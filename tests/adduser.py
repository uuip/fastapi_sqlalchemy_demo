"""Create a sample account in a database already migrated by Alembic."""

import asyncio

from app.core.db import engine, session_factory
from app.services.user import create_random_user


async def main() -> None:
    try:
        async with session_factory.begin() as session:
            user = await create_random_user(session)
        print(f"Created account {user.id}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
