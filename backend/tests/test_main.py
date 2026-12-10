from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

client = TestClient(app)


def test_root():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["version"] == settings.app_version


def test_liveness_check():
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_application_info():
    response = client.get("/api/v1/info")

    assert response.status_code == 200
    assert response.json() == {
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_env,
    }


def test_unknown_endpoint():
    response = client.get("/nonexistent")

    assert response.status_code == 404
