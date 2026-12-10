import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def app():
    return create_app(Settings(cors_origins=["http://localhost:3000"]))


@pytest.fixture
def client(app):
    # raise_server_exceptions=False so tests can see the 500 response the client would get.
    return TestClient(app, raise_server_exceptions=False)
