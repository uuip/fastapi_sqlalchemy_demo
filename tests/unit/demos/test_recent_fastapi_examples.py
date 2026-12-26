import json
from urllib.parse import quote


async def test_gzip_middleware_compresses_large_response(client):
    rsp = await client.get("/stream/csv", headers={"Accept-Encoding": "gzip"})

    assert rsp.status_code == 200
    assert rsp.headers["content-encoding"] == "gzip"


async def test_background_task_endpoint_schedules_email(client, monkeypatch):
    calls: list[tuple[str, str]] = []

    async def fake_send_email(email: str, message: str):
        calls.append((email, message))

    monkeypatch.setattr("app.api.demos.background.simulate_send_email", fake_send_email)

    rsp = await client.post("/bg/send-email", json={"email": "user@example.com"})

    assert rsp.status_code == 200
    assert rsp.json() == {"message": "Email task scheduled"}
    assert calls == [("user@example.com", "Welcome!")]


def test_simulate_send_email_is_async_to_avoid_blocking_workers():
    import inspect

    from app.api.demos.background import simulate_send_email

    assert inspect.iscoroutinefunction(simulate_send_email)


async def test_file_download_endpoint_serves_generated_sample(client):
    rsp = await client.get("/files/download")

    assert rsp.status_code == 200
    assert rsp.headers["content-type"].startswith("text/plain")
    assert rsp.headers["content-disposition"] == f"attachment; filename*=utf-8''{quote('示例文件.txt')}"
    assert rsp.text.strip()


async def test_stream_csv_returns_downloadable_csv(client):
    rsp = await client.get("/stream/csv")

    assert rsp.status_code == 200
    assert rsp.headers["content-type"].startswith("text/csv")
    assert rsp.headers["content-disposition"] == "attachment; filename=report.csv"
    assert rsp.text.splitlines()[0] == "id,name,score"


async def test_stream_json_lines_returns_each_model_as_json_line(client):
    rsp = await client.get("/stream/json-lines")

    assert rsp.status_code == 200
    assert json.loads(rsp.text.splitlines()[0]) == {"id": 0, "message": "Event 0 processed"}


async def test_sse_progress_resumes_from_last_event_id(client):
    rsp = await client.get("/stream/sse", headers={"Last-Event-ID": "8"})

    assert rsp.status_code == 200
    assert rsp.headers["content-type"].startswith("text/event-stream")
    assert "id: 9" in rsp.text
    assert "id: 8" not in rsp.text
    assert "event: done" in rsp.text


async def test_sse_reconnect_with_the_emitted_final_id_stops_reconnecting(client):
    ending = await client.get("/stream/sse", headers={"Last-Event-ID": "10"})
    assert ending.status_code == 200
    final_id = next(line.removeprefix("id: ") for line in ending.text.splitlines() if line.startswith("id: "))

    response = await client.get("/stream/sse", headers={"Last-Event-ID": final_id})

    assert response.status_code == 204
    assert response.content == b""
