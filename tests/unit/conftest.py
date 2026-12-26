import pytest
from httpx import ASGITransport, AsyncClient

from app.factory import create_app, wrap_cors


@pytest.fixture
def api():
    return create_app(include_admin=False)


@pytest.fixture
def app(api):
    return wrap_cors(api)


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
