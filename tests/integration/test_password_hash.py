import threading

import pytest
from sqlalchemy import select

from app.core.exceptions import ApiException
from app.core.password import password_hash, verify_password
from app.models import User
from app.services import user as user_service


async def test_duplicate_username_preserves_original_credentials(db_session):
    await user_service.create_user(db_session, username="existing", password="original", age=10)
    await db_session.commit()
    with pytest.raises(ApiException, match="Username already exists") as error:
        await user_service.create_user(db_session, username="existing", password="replacement", age=20)
    assert error.value.status_code == 409
    await db_session.rollback()

    stored = (await db_session.execute(select(User.username, User.age, User.password))).one()
    assert (stored.username, stored.age) == ("existing", 10)
    assert await verify_password("original", stored.password)


async def test_create_user_stores_single_hash_verifiable_by_plain_password(db_session):
    # select(User.password) skips the session cache and reads the value directly from the database.
    created = await user_service.create_user(db_session, username="hash-user", password="plain-pw", age=10)

    stored_hash = await db_session.scalar(select(User.password).where(User.username == "hash-user"))

    assert created.password == stored_hash
    assert stored_hash is not None
    assert stored_hash != "plain-pw"
    assert await verify_password("plain-pw", stored_hash)


async def test_password_hashing_runs_off_event_loop_for_create_user(db_session, monkeypatch):
    event_loop = threading.get_ident()
    threads = []
    original = password_hash.hash

    def track_hash(value):
        threads.append(threading.get_ident())
        return original(value)

    monkeypatch.setattr(password_hash, "hash", track_hash)
    await user_service.create_user(db_session, username="thread-user", password="example", age=10)
    assert len(threads) == 1
    assert threads[0] != event_loop
