from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db.session import SessionLocal, engine
from app.main import app

client = TestClient(app)


def test_database_connection():
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        assert result.scalar_one() == 1


def test_database_session():
    with SessionLocal() as session:
        result = session.execute(text("SELECT 1"))
        assert result.scalar_one() == 1


def test_readiness_check():
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "connected",
    }


def test_readiness_check_database_failure():
    with patch(
        "app.main.engine.connect",
        side_effect=OperationalError(
            "SELECT 1",
            {},
            Exception("Database unavailable"),
        ),
    ):
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["detail"] == "Database unavailable"
