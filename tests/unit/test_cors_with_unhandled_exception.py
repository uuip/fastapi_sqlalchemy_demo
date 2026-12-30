import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from httpx import ASGITransport, AsyncClient

from app.core.exception_handlers import install_exception_handlers


@pytest.mark.parametrize("wrap_entire_app", [True, False])
async def test_cors_must_wrap_server_error_responses(wrap_entire_app):
    api = FastAPI()
    install_exception_handlers(api)

    @api.get("/crash")
    async def crash():
        raise RuntimeError("boom")

    if wrap_entire_app:
        app = CORSMiddleware(api, allow_origins=["*"])
    else:
        api.add_middleware(CORSMiddleware, allow_origins=["*"])
        app = api

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/crash", headers={"Origin": "http://example.com"})

    assert response.status_code == 500
    assert response.json() == {"code": 500, "msg": "Internal server error", "data": None}
    assert response.headers.get("access-control-allow-origin") == ("*" if wrap_entire_app else None)
