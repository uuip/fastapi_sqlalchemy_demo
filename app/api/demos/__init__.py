from fastapi import APIRouter

from .background import bg_api
from .files import file_api
from .param_examples import example_api
from .streaming import stream_api

demo_router = APIRouter()
demo_router.include_router(example_api)
demo_router.include_router(bg_api)
demo_router.include_router(file_api)
demo_router.include_router(stream_api)
