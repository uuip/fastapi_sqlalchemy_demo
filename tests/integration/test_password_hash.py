import threading

from sqlalchemy import select

from app.core.password import password_hash, verify_password
from app.models import User
from app.services import user as user_service


async def test_create_user_stores_single_hash_verifiable_by_plain_password(db_session):
    # select(User.password) bypasses the identity map and returns the stored value.
    created = await user_service.create_user(db_session, username="hash-user", password="plain-pw", energy=10)

    stored_hash = await db_session.scalar(select(User.password).where(User.username == "hash-user"))

    assert created.password == stored_hash
    assert stored_hash is not None
    assert stored_hash != "plain-pw"
    assert await verify_password("plain-pw", stored_hash)


async def test_update_user_password_replaces_hash_correctly(db_session):
    created = await user_service.create_user(db_session, username="rehash-user", password="old-pw", energy=10)

    await user_service.update_user(db_session, user_id=created.id, fields={"password": "new-pw"})

    stored_hash = await db_session.scalar(select(User.password).where(User.id == created.id))

    assert created.password == stored_hash
    assert await verify_password("new-pw", stored_hash)
    assert not await verify_password("old-pw", stored_hash)


async def test_password_hashing_runs_off_event_loop_for_create_and_update(db_session, monkeypatch):
    event_loop = threading.get_ident()
    threads = []
    original = password_hash.hash

    def track_hash(value):
        threads.append(threading.get_ident())
        return original(value)

    monkeypatch.setattr(password_hash, "hash", track_hash)
    user = await user_service.create_user(db_session, username="thread-user", password="example", energy=10)
    await user_service.update_user(db_session, user_id=user.id, fields={"password": "changed"})
    assert len(threads) == 2
    assert all(thread != event_loop for thread in threads)
