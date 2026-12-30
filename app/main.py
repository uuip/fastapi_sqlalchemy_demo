import logging

from app.core.logging import setup_logging, unify_uvicorn_logging
from app.factory import create_app, wrap_cors

setup_logging()
unify_uvicorn_logging()
api = create_app()
app = wrap_cors(api)


if __name__ == "__main__":
    import uvicorn

    try:
        uvicorn.run(app, log_config=None, host="0.0.0.0", port=8000)
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Server is shutting down")
