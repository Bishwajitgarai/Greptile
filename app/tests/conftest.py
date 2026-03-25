import pytest
from fastapi.testclient import TestClient
from app.server.main import app

@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
