from http import HTTPStatus
from typing import Any

from pydantic import BaseModel, Field

VALIDATION_ERROR_MSG = "Request validation error"
DATABASE_ERROR_MSG = "Database operation failed"
INTERNAL_ERROR_MSG = "Internal server error"
BOOK_NOT_FOUND_MSG = "Book not found"
BOOK_NO_CONFLICT_MSG = "Book number already exists"


class Rsp[T](BaseModel):
    code: int = Field(200, description="response code")
    msg: str = Field("success", description="response description message")
    data: T | None = Field(None, description="response data")


class ValidationErrorItem(BaseModel):
    type: str = Field(description="validation error type")
    loc: list[str | int] = Field(description="validation error location")
    msg: str = Field(description="validation error message")
    input: Any = Field(None, description="invalid input value")
    ctx: dict[str, Any] | None = Field(None, description="validation context")
    url: str | None = Field(None, description="validation error documentation url")


class ErrorResponse[T = None](BaseModel):
    code: int = Field(description="error status code")
    msg: str = Field(description="error description message")
    data: T | None = Field(None, description="error details")


class ValidationErrorResponse(ErrorResponse[list[ValidationErrorItem]]):
    pass


def error_response(
    status_code: int,
    msg: str | None = None,
    *,
    model: type[ErrorResponse[Any]] = ErrorResponse,
    data: Any = None,
) -> dict[int, dict[str, Any]]:
    """Build one error example for API docs and check it with the response model."""
    description = HTTPStatus(status_code).phrase
    example = model(code=status_code, msg=description if msg is None else msg, data=data)
    return {
        status_code: {
            "model": model,
            "description": description,
            "content": {"application/json": {"example": example.model_dump(mode="json")}},
        }
    }


VALIDATION_ERROR = error_response(
    422,
    VALIDATION_ERROR_MSG,
    model=ValidationErrorResponse,
    data=[{"type": "missing", "loc": ["query", "field"], "msg": "Field required", "input": None}],
)
DEFAULT_RESPONSES = VALIDATION_ERROR | error_response(500, INTERNAL_ERROR_MSG)
DB_RESPONSES = VALIDATION_ERROR | error_response(500, DATABASE_ERROR_MSG)
BOOK_NOT_FOUND = error_response(404, BOOK_NOT_FOUND_MSG)
BOOK_NO_CONFLICT = error_response(409, BOOK_NO_CONFLICT_MSG)

_BEARER_EXAMPLES = {
    "missing_credentials": {
        "summary": "Missing credentials",
        "value": ErrorResponse(code=401, msg="Not authenticated").model_dump(mode="json"),
    },
    "invalid_credentials": {
        "summary": "Invalid credentials",
        "value": ErrorResponse(code=401, msg="Could not validate credentials").model_dump(mode="json"),
    },
}
BEARER_RESPONSES = {
    401: {
        "model": ErrorResponse,
        "description": HTTPStatus.UNAUTHORIZED.phrase,
        "content": {"application/json": {"examples": _BEARER_EXAMPLES}},
    }
}
