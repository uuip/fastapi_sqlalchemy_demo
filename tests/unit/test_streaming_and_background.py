import inspect

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.background import bg_api
from app.api.streaming import stream_api, stream_csv
from app.core.exception_handlers import install_exception_handlers


@pytest.fixture
async def client():
    app = FastAPI()
    install_exception_handlers(app)
    app.include_router(stream_api)
    app.include_router(bg_api)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_stream_csv_uses_async_generator():
    response = await stream_csv()

    assert inspect.isasyncgen(response.body_iterator)


@pytest.mark.parametrize("bad_id", ["-1", "11", "abc"])
async def test_sse_rejects_out_of_range_last_event_id(client, bad_id):
    response = await client.get("/stream/sse", headers={"Last-Event-ID": bad_id})

    assert response.status_code == 422


@pytest.mark.parametrize("bad_email", ["", "not-an-email", "a@b.com\nfake-log-line", "a@b"])
async def test_background_send_email_rejects_invalid_email(client, bad_email):
    response = await client.post("/bg/send-email", json={"email": bad_email})

    assert response.status_code == 422
