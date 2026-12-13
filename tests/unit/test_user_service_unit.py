from dataclasses import dataclass

import pytest

from app.services import user as user_service


@dataclass
class UserStub:
    id: int
    username: str
    password: str
    energy: int


class FakeSession:
    def __init__(self, user: UserStub | None):
        self.user = user
        self.flushes = 0

    async def get(self, model, ident):
        return self.user if self.user and self.user.id == ident else None

    async def flush(self):
        self.flushes += 1


async def test_update_user_rejects_disallowed_fields_before_touching_session():
    session = FakeSession(UserStub(id=1, username="alice", password="pw", energy=10))

    with pytest.raises(ValueError, match="id"):
        await user_service.update_user(session, user_id=1, fields={"id": 999})

    assert session.flushes == 0
    assert session.user.id == 1


async def test_update_user_with_empty_fields_skips_flush():
    user = UserStub(id=1, username="alice", password="pw", energy=10)
    session = FakeSession(user)

    result = await user_service.update_user(session, user_id=1, fields={})

    assert result is user
    assert session.flushes == 0
