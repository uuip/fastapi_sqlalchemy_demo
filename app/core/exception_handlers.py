import logging
from collections.abc import Mapping
from http.client import responses
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.utils import is_body_allowed_for_status_code
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import ApiException
from app.core.logging import SENSITIVE_FIELDS, pretty_data, redact_data
from app.schemas.response import (
    DATABASE_ERROR_MSG,
    INTERNAL_ERROR_MSG,
    VALIDATION_ERROR_MSG,
    ErrorResponse,
)

logger = logging.getLogger(__name__)


def _error_response(
    status_code: int,
    msg: str,
    *,
    data: Any = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    if not is_body_allowed_for_status_code(status_code):
        return Response(status_code=status_code, headers=headers)
    body = ErrorResponse[Any](code=status_code, msg=msg, data=data)
    return JSONResponse(body.model_dump(mode="json"), status_code=status_code, headers=headers)


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiException)
    async def api_error(request: Request, exc: ApiException) -> Response:
        return _error_response(exc.status_code, exc.msg, headers=exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if isinstance(exc.detail, str):
            return _error_response(exc.status_code, exc.detail, headers=exc.headers)
        return _error_response(
            exc.status_code,
            responses.get(exc.status_code, "HTTP error"),
            data=jsonable_encoder(exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        encoders = {ValueError: str, bytes: lambda _: "<binary>"}
        errors = redact_data(jsonable_encoder(exc.errors(), custom_encoder=encoders))
        for error in errors:
            if "input" in error and any(str(part).casefold() in SENSITIVE_FIELDS for part in error["loc"]):
                error["input"] = "***"
        logger.warning("Request validation error: %s %s\n%s", request.method, request.url.path, pretty_data(errors))
        return _error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, VALIDATION_ERROR_MSG, data=errors)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> Response:
        logger.error("Database operation error: %s %s", request.method, request.url.path, exc_info=exc)
        return _error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, DATABASE_ERROR_MSG)

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> Response:
        # Log traceback here too so non-Uvicorn runtimes and tests never lose error context.
        logger.error("Unhandled error: %s %s", request.method, request.url.path, exc_info=exc)
        return _error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, INTERNAL_ERROR_MSG)
