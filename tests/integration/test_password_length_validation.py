"""Check the max length limits for passwords and book titles."""

from app.schemas.auth import PASSWORD_MAX_LENGTH
from app.schemas.book import TITLE_MAX_LENGTH
from tests.integration.helpers import create_book

LONG_TITLE = "x" * (TITLE_MAX_LENGTH + 1)
LONG_PASSWORD = "x" * (PASSWORD_MAX_LENGTH + 1)


async def test_login_rejects_overlong_password(client):
    rsp = await client.post("/token", json={"username": "any", "password": LONG_PASSWORD})

    assert rsp.status_code == 422
    body = rsp.json()
    assert body["code"] == 422
    assert any(issue["loc"] == ["body", "password"] for issue in body["data"])


async def test_create_book_rejects_overlong_title(authorized_client):
    rsp = await authorized_client.post(
        "/books",
        json={"book_no": "u", "title": LONG_TITLE, "pages": 1},
    )

    assert rsp.status_code == 422
    body = rsp.json()
    assert any(issue["loc"] == ["body", "title"] for issue in body["data"])


async def test_replace_book_rejects_overlong_title(authorized_client, db_session):
    target = await create_book(db_session, book_no="replace-target", pages=1)

    rsp = await authorized_client.put(
        f"/books/{target.id}",
        json={"book_no": "replace-target", "title": LONG_TITLE, "pages": 1},
    )

    assert rsp.status_code == 422
    body = rsp.json()
    assert any(issue["loc"] == ["body", "title"] for issue in body["data"])


async def test_patch_book_rejects_overlong_title(authorized_client, db_session):
    target = await create_book(db_session, book_no="patch-target", pages=1)

    rsp = await authorized_client.patch(f"/books/{target.id}", json={"title": LONG_TITLE})

    assert rsp.status_code == 422
    body = rsp.json()
    assert any(issue["loc"] == ["body", "title"] for issue in body["data"])
