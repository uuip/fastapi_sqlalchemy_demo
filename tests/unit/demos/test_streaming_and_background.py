import inspect

import pytest


async def test_stream_csv_uses_async_generator():
    from app.api.demos.streaming import stream_csv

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
