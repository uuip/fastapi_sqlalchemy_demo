from http import HTTPStatus
from typing import Any

from pydantic import BaseModel, Field

VALIDATION_ERROR_MSG = "Request validation error"
DATABASE_ERROR_MSG = "Database operation failed"
INTERNAL_ERROR_MSG = "Internal server error"


class Rsp[T](BaseModel):
    code: int = Field(200, description="response code")
    msg: str = Field("success", description="response description message")
    data: T | None = Field(None, description="response data")

    def __init__(self, data: T | None = None, **kwargs: Any) -> None:
        super().__init__(data=data, **kwargs)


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
    examples: dict[str, tuple[str, str]] | None = None,
) -> dict[int, dict[str, Any]]:
    """Build an OpenAPI responses mapping that can be combined with other status codes."""
    if examples is not None and (msg is not None or data is not None):
        raise ValueError("Cannot combine 'examples' with 'msg' or 'data'")

    description = HTTPStatus(status_code).phrase
    if examples is not None:
        payload: dict[str, Any] = {
            "examples": {
                name: {
                    "summary": summary,
                    "value": model(code=status_code, msg=example_msg).model_dump(mode="json"),
                }
                for name, (summary, example_msg) in examples.items()
            }
        }
    else:
        example = model(code=status_code, msg=description if msg is None else msg, data=data)
        payload = {"example": example.model_dump(mode="json")}

    return {
        status_code: {
            "model": model,
            "description": description,
            "content": {"application/json": payload},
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
BEARER_RESPONSES = error_response(
    401,
    examples={
        "missing_credentials": ("Missing credentials", "Not authenticated"),
        "invalid_credentials": ("Invalid credentials", "Could not validate credentials"),
    },
)
