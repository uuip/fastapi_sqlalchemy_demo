from pathlib import Path

from fastapi import APIRouter, status
from fastapi.responses import FileResponse

from app.core.exceptions import ApiException
from app.schemas.response import DEFAULT_RESPONSES, error_response

# Relative to the process working directory; matches main.py's StaticFiles(directory="static").
STATIC_DIR = Path("static")

file_api = APIRouter(prefix="/files", tags=["File Download"], responses=DEFAULT_RESPONSES)


def _resolve_download_path(filename: str) -> Path:
    static_dir = STATIC_DIR.resolve()
    try:
        file_path = (static_dir / filename).resolve(strict=True)
    except (FileNotFoundError, OSError):
        raise ApiException(msg="File not found", status_code=status.HTTP_404_NOT_FOUND) from None

    if not file_path.is_relative_to(static_dir) or not file_path.is_file():
        raise ApiException(msg="File not found", status_code=status.HTTP_404_NOT_FOUND)

    return file_path


@file_api.get(
    "/download/{filename}",
    response_class=FileResponse,
    responses={
        200: {
            "description": "File attachment (sample.txt is plain text)",
            "content": {
                "text/plain": {},
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
            },
        },
        **error_response(404, "File not found"),
    },
)
async def download_file(filename: str):
    file_path = _resolve_download_path(filename)
    return FileResponse(path=file_path, filename=filename)
