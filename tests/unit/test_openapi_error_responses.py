async def test_openapi_schema_includes_uniform_error_response_components(client):
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    schemas = response.json()["components"]["schemas"]
    assert "ErrorResponse" in schemas
    assert "ValidationErrorResponse" in schemas
    assert "ValidationErrorItem" in schemas


async def test_openapi_documents_restful_book_error_responses(client):
    response = await client.get("/openapi.json")

    schema = response.json()
    get_book_responses = schema["paths"]["/books/{book_id}"]["get"]["responses"]

    assert get_book_responses["404"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert get_book_responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ValidationErrorResponse"
    )
    assert "404" not in schema["paths"]["/books"]["get"]["responses"]
    assert "404" not in schema["paths"]["/books"]["post"]["responses"]
    post_book_responses = schema["paths"]["/books"]["post"]["responses"]
    assert post_book_responses["401"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert post_book_responses["409"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert "Location" in post_book_responses["201"]["headers"]
    assert schema["paths"]["/book/{id}"]["get"]["responses"]["404"] == get_book_responses["404"]
    assert schema["paths"]["/book/add"]["post"]["responses"]["409"] == post_book_responses["409"]


async def test_openapi_documents_auth_and_validation_error_responses(client):
    response = await client.get("/openapi.json")

    schema = response.json()
    login_responses = schema["paths"]["/token"]["post"]["responses"]
    update_responses = schema["paths"]["/book/update"]["post"]["responses"]

    assert login_responses["401"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert login_responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ValidationErrorResponse")
    assert update_responses["401"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert update_responses["404"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")


async def test_openapi_documents_book_query_and_demo_error_responses(client):
    response = await client.get("/openapi.json")

    schema = response.json()
    query_responses = schema["paths"]["/book/q"]["get"]["responses"]
    demo_error_responses = schema["paths"]["/example/business-error"]["get"]["responses"]

    assert "400" not in query_responses
    assert query_responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ValidationErrorResponse")
    assert query_responses["500"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert demo_error_responses["400"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")


async def test_openapi_validation_error_response_documents_data_items(client):
    response = await client.get("/openapi.json")

    schemas = response.json()["components"]["schemas"]
    validation_response = schemas["ValidationErrorResponse"]
    data_schema = validation_response["properties"]["data"]["anyOf"][0]

    assert data_schema["type"] == "array"
    assert data_schema["items"]["$ref"].endswith("/ValidationErrorItem")


async def test_openapi_error_examples_omit_null_data(client):
    response = await client.get("/openapi.json")

    schema = response.json()
    login_401 = schema["paths"]["/token"]["post"]["responses"]["401"]
    book_404 = schema["paths"]["/books/{book_id}"]["get"]["responses"]["404"]
    demo_400 = schema["paths"]["/example/business-error"]["get"]["responses"]["400"]
    query_422 = schema["paths"]["/book/q"]["get"]["responses"]["422"]
    query_500 = schema["paths"]["/book/q"]["get"]["responses"]["500"]
    update_401 = schema["paths"]["/book/update"]["post"]["responses"]["401"]
    update_404 = schema["paths"]["/book/update"]["post"]["responses"]["404"]
    add_book_500 = schema["paths"]["/book/add"]["post"]["responses"]["500"]

    assert login_401["content"]["application/json"]["example"] == {
        "code": 401,
        "msg": "Incorrect username or password",
    }
    assert book_404["content"]["application/json"]["example"] == {
        "code": 404,
        "msg": "Book not found",
    }
    assert demo_400["content"]["application/json"]["example"] == {
        "code": 400,
        "msg": "demo error",
    }
    assert query_422["content"]["application/json"]["example"]["data"][0]["loc"] == ["query", "field"]
    assert query_500["content"]["application/json"]["example"] == {
        "code": 500,
        "msg": "Database operation failed",
    }
    assert add_book_500["content"]["application/json"]["example"] == {
        "code": 500,
        "msg": "Database operation failed",
    }
    assert update_401["content"]["application/json"]["examples"]["missing_credentials"]["value"] == {
        "code": 401,
        "msg": "Not authenticated",
    }
    assert update_401["content"]["application/json"]["examples"]["invalid_credentials"]["value"] == {
        "code": 401,
        "msg": "Could not validate credentials",
    }
    assert update_404["content"]["application/json"]["example"] == {
        "code": 404,
        "msg": "Book not found",
    }

    error_response = schema["components"]["schemas"]["ErrorResponse"]
    assert error_response["properties"]["data"]["type"] == "null"


async def test_openapi_validation_errors_all_use_runtime_error_response_shape(client):
    response = await client.get("/openapi.json")

    schema = response.json()
    wrong_validation_refs = []
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            response_422 = operation.get("responses", {}).get("422")
            if not response_422:
                continue
            response_schema = response_422["content"]["application/json"]["schema"]
            ref = response_schema.get("$ref", "")
            if not ref.endswith("/ValidationErrorResponse"):
                wrong_validation_refs.append((method.upper(), path, ref))

    assert wrong_validation_refs == []


async def test_openapi_error_examples_have_code_equal_to_status(client):
    """Docs rule: example.code must match the HTTP status code it belongs to."""
    response = await client.get("/openapi.json")

    schema = response.json()
    mismatches: list[tuple] = []
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            for status_code, resp in operation.get("responses", {}).items():
                if not status_code.startswith(("4", "5")):
                    continue
                content = resp.get("content", {}).get("application/json", {})
                if "example" in content and content["example"].get("code") != int(status_code):
                    mismatches.append((method.upper(), path, status_code, content["example"]))
                for name, example in content.get("examples", {}).items():
                    if example["value"].get("code") != int(status_code):
                        mismatches.append((method.upper(), path, status_code, name, example["value"]))

    assert mismatches == []
