"""Authenticate existing integration clients without bypassing the real JWT guard."""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.auth import User
from app.schemas.auth import Role

TEST_CONFIG = AuthSettings(
    _env_file=None, jwt_secret="only-for-isolated-tests-" + "x" * 40
)
TEST_PASSWORD = "only-for-test-fixtures-12345"
TEST_HASH = hash_password(TEST_PASSWORD)


def seed_user(db: Session, role: Role = Role.ADMIN, active: bool = True) -> User:
    user = User(
        email=f"test-{uuid4().hex}@example.com",
        password_hash=TEST_HASH,
        role=role.value,
        is_active=active,
        token_version=0,
        failed_attempts=0,
    )
    db.add(user)
    db.flush()
    db.commit()
    return user


def authenticate_client(client: TestClient, connection, monkeypatch) -> User:
    monkeypatch.setitem(
        app.dependency_overrides, get_auth_settings, lambda: TEST_CONFIG
    )
    with Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as db:
        user = seed_user(db)
        token = create_access_token(user, TEST_CONFIG)
    client.headers["Authorization"] = f"Bearer {token}"
    return user
