from tests.integration.helpers import create_user


async def test_log_request_records_successful_business_query(client, db_session, request_logs):
    await create_user(db_session, username="below-threshold", energy=100)
    matched = await create_user(db_session, username="matched", energy=200)

    response = await client.get("/account/q", params={"energy": 150, "size": 1})

    assert response.status_code == 200
    assert response.json()["data"][0]["id"] == matched.id
    assert request_logs.messages == ["GET /account/q query: {'energy': '150', 'size': '1'}"]


async def test_log_request_records_business_error_query_before_exception_handler(client, request_logs):
    response = await client.get("/account/q", params={"energy": 0})

    assert response.status_code == 400
    assert response.json()["msg"] == "demo error"
    assert request_logs.messages == ["GET /account/q query: {'energy': '0'}"]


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
    response = await client.post("/example/json-body", json={"item": {"password": "private-value"}, "item2": 5})

    assert response.status_code == 422
    assert response.json()["data"][0]["loc"] == ["body", "item", "name"]
    assert "private-value" not in response.text
    assert "private-value" not in caplog.text
    assert sum(message.startswith("POST /example/json-body body:") for message in caplog.messages) == 1
    assert sum(message.startswith("Request validation error:") for message in caplog.messages) == 1
