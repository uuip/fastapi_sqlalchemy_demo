from http import HTTPStatus

import pytest
from pydantic import ValidationError

from app.schemas.response import (
    BEARER_RESPONSES,
    DEFAULT_RESPONSES,
    ErrorResponse,
    ValidationErrorItem,
    ValidationErrorResponse,
    error_response,
)


def test_error_response_exposes_uniform_error_fields():
    response = ErrorResponse(code=404, msg="Resource not found")

    assert response.model_dump() == {"code": 404, "msg": "Resource not found", "data": None}


def test_error_response_can_document_validation_error_details():
    response = ErrorResponse[list[ValidationErrorItem]](
        code=422,
        msg="Request validation error",
        data=[
            {
                "type": "greater_than_equal",
                "loc": ["query", "energy"],
                "msg": "Input should be greater than or equal to 0",
                "input": -1,
            }
        ],
    )

    assert response.model_dump()["data"][0]["loc"] == ["query", "energy"]


def test_error_response_schema_can_specialize_data_field():
    schema = ErrorResponse[list[ValidationErrorItem]].model_json_schema()

    data_schema = schema["properties"]["data"]["anyOf"][0]
    assert data_schema["type"] == "array"
    assert data_schema["items"]["$ref"].endswith("/ValidationErrorItem")


@pytest.mark.parametrize(
    "status_code",
    [400, 401, 404, 422, 500],
)
def test_error_response_description_comes_from_http_status(status_code):
    assert error_response(status_code, "x")[status_code]["description"] == HTTPStatus(status_code).phrase


def test_error_response_default_msg_falls_back_to_http_status_phrase():
    assert error_response(404)[404]["content"]["application/json"]["example"]["msg"] == HTTPStatus.NOT_FOUND.phrase


def test_error_response_example_preserves_custom_msg():
    resp = error_response(404, "Account not found")[404]
    example = resp["content"]["application/json"]["example"]
    assert example == {"code": 404, "msg": "Account not found", "data": None}


@pytest.mark.parametrize(
    ("status_code", "msg"),
    [
        (400, "demo error"),
        (401, "Incorrect username or password"),
        (404, "User not found"),
        (422, "Request validation error"),
        (500, "Database operation failed"),
    ],
)
def test_error_response_example_code_equals_status_code(status_code, msg):
    example = error_response(status_code, msg)[status_code]["content"]["application/json"]["example"]
    assert example["code"] == status_code


def test_error_response_examples_path_documents_multiple_runtime_messages():
    examples = BEARER_RESPONSES[401]["content"]["application/json"]["examples"]
    assert examples["missing_credentials"]["value"] == {
        "code": 401,
        "msg": "Not authenticated",
        "data": None,
    }
    assert examples["invalid_credentials"]["value"] == {
        "code": 401,
        "msg": "Could not validate credentials",
        "data": None,
    }


def test_default_router_responses_msg_matches_runtime_handlers():
    assert DEFAULT_RESPONSES[422]["content"]["application/json"]["example"]["msg"] == "Request validation error"
    assert DEFAULT_RESPONSES[500]["content"]["application/json"]["example"]["msg"] == "Internal server error"


def test_default_router_responses_validation_data_items_schema():
    assert DEFAULT_RESPONSES[422]["model"] is ValidationErrorResponse
    data = DEFAULT_RESPONSES[422]["content"]["application/json"]["example"]["data"]
    assert data[0]["loc"] == ["query", "field"]


def test_error_response_validates_example_against_model():
    with pytest.raises(ValidationError):
        error_response(400, "Bad input", data={"unexpected": True})

    with pytest.raises(ValidationError):
        error_response(422, "Invalid", model=ValidationErrorResponse, data=[{"bad": "item"}])


def test_error_response_rejects_mixing_examples_with_msg_or_data():
    with pytest.raises(ValueError, match="examples"):
        error_response(401, "Conflict", examples={"a": ("A", "msg")})

    with pytest.raises(ValueError, match="examples"):
        error_response(401, data={"k": "v"}, examples={"a": ("A", "msg")})
