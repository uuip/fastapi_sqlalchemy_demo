from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import Response

from app.schemas.response import DEFAULT_RESPONSES

file_api = APIRouter(prefix="/files", tags=["File Download"], responses=DEFAULT_RESPONSES)

SAMPLE_FILENAME = "示例文件.txt"
SAMPLE_CONTENT = b"This file is generated in memory for the download example.\n"


@file_api.get(
    "/download",
    response_class=Response,
    responses={200: {"description": "Generated text attachment", "content": {"text/plain": {}}}},
)
async def download_sample() -> Response:
    # Non-ASCII filenames need the RFC 5987 filename* form.
    # For a file on disk, FileResponse streams it and builds this header from filename:
    # return FileResponse(path, filename=SAMPLE_FILENAME)
    return Response(
        SAMPLE_CONTENT,
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename*=utf-8''{quote(SAMPLE_FILENAME)}"},
    )
