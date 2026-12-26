from typing import Annotated

from fastapi import APIRouter, Body, Depends, Form, Path, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

from app.core.exceptions import ApiException
from app.core.logging import log_request
from app.schemas.response import DEFAULT_RESPONSES, error_response

example_api = APIRouter(prefix="/example", tags=["Parameter Examples"], responses=DEFAULT_RESPONSES)


class Item(BaseModel):
    name: str
    description: str | None = None


class Pagination(BaseModel):
    limit: int = Field(100, gt=0, le=100)
    offset: int = Field(0, ge=0)


class UploadResult(BaseModel):
    filename: str | None
    content_type: str | None
    template_id: int


# The default-value forms below are for comparison. Prefer Annotated for new parameters.
@example_api.get("/path-params/{uid}/{uid2}/{uid3}")
async def path_params(uid: int, uid2: Annotated[int, Path()], uid3: int = Path()) -> tuple[int, int, int]:
    """
    GET http://127.0.0.1:8000/example/path-params/1/2/3
    """
    return uid, uid2, uid3


@example_api.get("/query-params", dependencies=[Depends(log_request)])
async def query_params(
    q: str, q2: Annotated[str | None, Query(max_length=50)] = None, q3: str | None = Query(default=None, max_length=50)
) -> tuple[str, str | None, str | None]:
    """
    GET http://127.0.0.1:8000/example/query-params?q=a&q2=b&q3=c
    """
    return q, q2, q3


# Both Depends() forms build models from query fields. See app.deps for direct binding with Query().
@example_api.get("/query-model")
async def query_model(
    query: Annotated[Pagination, Depends()],
    q4: Item = Depends(),  # noqa: B008
) -> tuple[Pagination, Item]:
    return query, q4


# {
#   "item": {
#     "name": "string",
#     "description": "string"
#   },
#   "item2": 5
# }
@example_api.post("/json-body", dependencies=[Depends(log_request)])
async def json_body(item: Item, item2: Annotated[int, Body()]) -> tuple[Item, int]:
    return item, item2


# {
#   "item":3,
#   "item2": 4
# }
# return [3, 4]
@example_api.post("/scalar-body")
async def scalar_body(item: Annotated[int, Body()], item2: int = Body()) -> tuple[int, int]:
    return item, item2


# A single scalar body accepts a bare JSON value by default. With embed=True, send {"data": 33}.
@example_api.post("/embedded-scalar")
async def embedded_scalar(data: Annotated[int, Body(embed=True)]) -> int:
    return data


@example_api.post("/upload")
async def upload_files(files: list[UploadFile], template_ids: Annotated[list[int], Form()]) -> list[UploadResult]:
    """
    POST http://127.0.0.1:8000/example/upload
    Content-Type: multipart/form-data

    files: file1.pdf
    files: file2.pdf
    template_ids: 101
    template_ids: 102
    """
    if len(files) != len(template_ids):
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "template_ids"),
                    "msg": f"files ({len(files)}) and template_ids ({len(template_ids)}) length mismatch",
                }
            ]
        )
    return [
        UploadResult(filename=f.filename, content_type=f.content_type, template_id=tid)
        for f, tid in zip(files, template_ids, strict=True)
    ]


@example_api.post(
    "/raw-body",
    openapi_extra={"requestBody": {"content": {"text/plain": {"schema": {"type": "string", "example": "Hello"}}}}},
)
async def raw_body(request: Request) -> str:
    """Read UTF-8 text directly from the request."""
    body = await request.body()
    try:
        return body.decode()
    except UnicodeDecodeError as exc:
        raise RequestValidationError(
            [{"type": "string_unicode", "loc": ("body",), "msg": "Expected UTF-8 text"}]
        ) from exc


@example_api.get(
    "/business-error",
    dependencies=[Depends(log_request)],
    responses=error_response(400, "demo error"),
    summary="Trigger a business error (400)",
)
async def business_error(fail: Annotated[bool, Query(description="Pass true to trigger a 400 ApiException.")] = True):
    if fail:
        raise ApiException("demo error")
    return {"ok": True}


@example_api.post(
    "/raw-form",
    openapi_extra={
        "requestBody": {
            "content": {
                "application/x-www-form-urlencoded": {
                    "schema": {
                        "type": "object",
                        "properties": {"template_ids": {"type": "array", "items": {"type": "string"}}},
                    }
                }
            }
        }
    },
)
async def raw_form(request: Request) -> dict[str, list[str]]:
    """Return all values for each text field. Use /example/upload for files."""
    async with request.form() as form:
        return {key: [value for value in form.getlist(key) if isinstance(value, str)] for key in form}
