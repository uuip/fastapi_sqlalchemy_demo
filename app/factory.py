from contextlib import asynccontextmanager
from importlib.util import find_spec

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api import api_router
from app.config import settings
from app.core import db
from app.core.exception_handlers import install_exception_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await db.engine.dispose()


def create_app(*, include_admin: bool = True) -> FastAPI:
    app = FastAPI(
        title="FastAPI SQLAlchemy Demo",
        description="A demonstration project using FastAPI with SQLAlchemy",
        version="1.0.0",
        lifespan=lifespan,
        openapi_url=settings.openapi_url,
        telemetry={"operation_spans": False, "exclude": lambda scope: scope["path"] == "/health"},
    )
    install_exception_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.get("/health", description="Health check")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(api_router)
    if include_admin and find_spec("sqladmin") and find_spec("app.admin"):
        from app.admin import register_admin

        register_admin(app)

    return app


def wrap_cors(app: FastAPI) -> CORSMiddleware:
    # Wrap ServerErrorMiddleware too, so even unexpected 500 errors include CORS headers.
    return CORSMiddleware(app, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
