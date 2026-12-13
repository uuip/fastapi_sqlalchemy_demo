from sqlalchemy import select

from app.core.password import verify_password
from app.models import User
from app.services import user as user_service


async def test_create_read_update_user_through_crud_entrypoints(db_session):
    created = await user_service.create_user(
        db_session,
        username="service-user",
        password="secret",
        energy=10,
    )

    assert created.id is not None
    assert created.username == "service-user"
    assert created.energy == 10

    read = await user_service.get_user(db_session, user_id=created.id)

    assert read == created

    replaced = await user_service.update_user(
        db_session,
        user_id=created.id,
        fields={"username": "service-user-replaced", "password": "new-secret", "energy": 20},
    )

    assert replaced == created
    assert replaced.username == "service-user-replaced"
    assert replaced.energy == 20
    assert await verify_password("new-secret", replaced.password)

    patched = await user_service.update_user(
        db_session,
        user_id=created.id,
        fields={"energy": 30},
    )

    assert patched == created
    assert patched.username == "service-user-replaced"
    assert patched.energy == 30

    stored = await db_session.scalar(select(User).where(User.id == created.id))
    assert stored == created


async def test_update_user_returns_none_when_updating_missing_user(db_session):
    result = await user_service.update_user(
        db_session,
        user_id=999999,
        fields={"energy": 30},
    )

    assert result is None


async def test_update_user_with_empty_fields_is_a_noop(db_session):
    created = await user_service.create_user(db_session, username="noop-user", password="secret", energy=10)

    result = await user_service.update_user(db_session, user_id=created.id, fields={})

    assert result == created
    assert result.username == "noop-user"
    assert result.energy == 10


async def test_create_user_flushes_without_owning_transaction(db_session, monkeypatch):
    calls = {"commit": 0}
    real_commit = db_session.commit

    async def count_commit():
        calls["commit"] += 1
        await real_commit()

    monkeypatch.setattr(db_session, "commit", count_commit)

    user = await user_service.create_user(
        db_session,
        username="deferred-user",
        password="secret",
        energy=10,
    )

    assert user.id is not None
    assert calls["commit"] == 0
