async def test_example_query_params_returns_values(client):
    rsp = await client.get("/example/query-params", params={"q": "a", "q2": "b", "q3": "c"})

    assert rsp.status_code == 200
    assert rsp.json() == ["a", "b", "c"]


async def test_example_json_body_returns_models_and_scalar_body(client):
    rsp = await client.post(
        "/example/json-body",
        json={"item": {"name": "book", "description": "demo"}, "item2": 5},
    )

    assert rsp.status_code == 200
    assert rsp.json() == [{"name": "book", "description": "demo"}, 5]


async def test_example_raw_body_returns_json_encoded_bytes(client):
    rsp = await client.post("/example/raw-body", content=b"raw-data")

    assert rsp.status_code == 200
    assert rsp.json() == "raw-data"


async def test_example_upload_returns_422_when_file_and_template_counts_differ(client):
    rsp = await client.post(
        "/example/upload",
        files=[
            ("files", ("one.txt", b"one", "text/plain")),
            ("files", ("two.txt", b"two", "text/plain")),
        ],
        data={"template_ids": "101"},
    )

    assert rsp.status_code == 422
    assert rsp.json()["msg"] == "Request validation error"
    assert rsp.json()["data"][0]["loc"] == ["body", "template_ids"]
    assert rsp.json()["data"][0]["msg"] == "files (2) and template_ids (1) length mismatch"


async def test_raw_form_preserves_multiple_values(client):
    response = await client.post("/example/raw-form", data={"template_ids": ["101", "102"], "name": "demo"})
    assert response.status_code == 200
    assert response.json() == {"template_ids": ["101", "102"], "name": ["demo"]}


async def test_raw_body_rejects_non_utf8_input(client):
    response = await client.post(
        "/example/raw-body", content=b"\xff", headers={"Content-Type": "application/octet-stream"}
    )
    assert response.status_code == 422
    assert response.json()["data"][0]["loc"] == ["body"]


async def test_log_request_records_json_body_for_existing_endpoint(client, request_logs):
    response = await client.post(
        "/example/json-body",
        json={"item": {"name": "book", "description": "demo"}, "item2": 5},
    )

    assert response.status_code == 200
    assert response.json() == [{"name": "book", "description": "demo"}, 5]
    assert request_logs.messages == [
        "POST /example/json-body body: {'item': {'name': 'book', 'description': 'demo'}, 'item2': 5}"
    ]


async def test_log_request_redacts_input_even_when_validation_fails(client, caplog):
    caplog.set_level("INFO", logger="app.core.logging")
    response = await client.post(
        "/example/json-body?api_key=private-query",
        json={"item": {"password": "private-value", "Api-Key": "private-body"}, "item2": 5},
    )

    assert response.status_code == 422
    assert response.json()["data"][0]["loc"] == ["body", "item", "name"]
    assert response.json()["data"][0]["input"] == {"password": "***", "Api-Key": "***"}
    assert "private-" not in response.text
    assert "private-" not in caplog.text
    assert sum(message.startswith("POST /example/json-body body:") for message in caplog.messages) == 1
    assert sum(message.startswith("Request validation error:") for message in caplog.messages) == 1


async def test_large_invalid_body_is_not_repeated_in_validation_log(client, caplog):
    caplog.set_level("INFO", logger="app.core.logging")
    text = "x" * 70_000 + "end-of-input"
    response = await client.post("/example/json-body", json={"item": {"description": text}, "item2": "bad-int"})

    assert response.status_code == 422
    missing, invalid = response.json()["data"]
    assert missing["input"] == {"description": text}
    assert invalid["input"] == "bad-int"
    assert "bytes, omitted" in caplog.text
    (warning,) = [m for m in caplog.messages if m.startswith("Request validation error:")]
    assert "end-of-input" not in warning
    assert "bad-int" not in warning
    assert len(warning.encode()) < 1024
    for issue in (missing, invalid):
        assert issue["loc"][-1] in warning
        assert issue["type"] in warning
        assert issue["msg"] in warning


async def test_upload_pairs_each_file_with_its_template(client):
    response = await client.post(
        "/example/upload",
        files=[("files", ("one.txt", b"one", "text/plain")), ("files", ("two.txt", b"two", "text/plain"))],
        data={"template_ids": ["20", "10"]},
    )
    assert response.status_code == 200
    assert response.json() == [
        {"filename": "one.txt", "content_type": "text/plain", "template_id": 20},
        {"filename": "two.txt", "content_type": "text/plain", "template_id": 10},
    ]


async def test_business_error_demo_logs_query_and_returns_400(client, request_logs):
    response = await client.get("/example/business-error", params={"fail": "true"})

    assert response.status_code == 400
    assert response.json() == {"code": 400, "msg": "demo error", "data": None}
    assert request_logs.messages == ["GET /example/business-error query: {'fail': 'true'}"]

    ok = await client.get("/example/business-error", params={"fail": "false"})
    assert ok.status_code == 200
    assert ok.json() == {"ok": True}
