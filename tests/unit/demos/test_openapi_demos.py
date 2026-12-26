async def test_streams_document_json_errors_without_changing_success_media_types(client):
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path, media_type in (
        ("/stream/json-lines", "application/jsonl"),
        ("/stream/csv", "text/csv"),
        ("/stream/sse", "text/event-stream"),
    ):
        responses = paths[path]["get"]["responses"]
        assert set(responses["200"]["content"]) == {media_type}
        assert set(responses["500"]["content"]) == {"application/json"}
        error = responses["500"]["content"]["application/json"]
        assert error["schema"]["$ref"].endswith("/ErrorResponse")
        assert error["example"] == {"code": 500, "msg": "Internal server error"}


async def test_sse_validation_errors_are_json_and_success_is_streamed(client):
    schema = (await client.get("/openapi.json")).json()
    responses = schema["paths"]["/stream/sse"]["get"]["responses"]
    assert set(responses["200"]["content"]) == {"text/event-stream"}
    assert "content" not in responses["204"]
    assert set(responses["422"]["content"]) == {"application/json"}
    response = await client.get("/stream/sse", headers={"Last-Event-ID": "invalid"})
    assert response.status_code == 422
    assert response.json()["code"] == 422
    assert response.json()["data"][0]["loc"][:2] == ["header", "last-event-id"]


async def test_demo_routes_and_content_types(client):
    schema = (await client.get("/openapi.json")).json()
    paths = schema["paths"]
    assert "/example/query-params" in paths
    email = paths["/bg/send-email"]["post"]["responses"]["200"]["content"]["application/json"]
    model = schema["components"]["schemas"][email["schema"]["$ref"].split("/")[-1]]
    assert model["required"] == ["message"]
    files = paths["/files/download"]["get"]["responses"]
    assert set(files["200"]["content"]) == {"text/plain"}
    assert set(files["500"]["content"]) == {"application/json"}
