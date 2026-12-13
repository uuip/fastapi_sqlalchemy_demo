import logging
from contextlib import asynccontextmanager
from importlib.util import find_spec

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import api_router
from app.config import STATIC_DIR, settings
from app.core.db import engine
from app.core.exception_handlers import install_exception_handlers
from app.core.logging import setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await engine.dispose()


def create_app(
    *,
    openapi_url: str | None = settings.openapi_url,
    include_admin: bool = True,
) -> FastAPI:
    app = FastAPI(
        title="FastAPI SQLAlchemy Demo",
        description="A demonstration project using FastAPI with SQLAlchemy",
        version="1.0.0",
        lifespan=lifespan,
        openapi_url=openapi_url,
    )
    setup_logging()
    # app.core.logging.unify_uvicorn_logging() can also route Uvicorn logs through the root logger.
    install_exception_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.post("/health", description="Health check")
    @app.get("/health", description="Health check")
    async def health():
        return {"ok": True}

    app.include_router(api_router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    if include_admin and find_spec("sqladmin") and find_spec("app.admin"):
        from app.admin import register_admin

        register_admin(app)
    return app


api = create_app()
# Wrap ServerErrorMiddleware too, so even unexpected errors carry CORS headers.
app = CORSMiddleware(api, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


if __name__ == "__main__":
    import uvicorn

    try:
        uvicorn.run(app, log_config=None, host="0.0.0.0", port=8000)
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Server is shutting down")
