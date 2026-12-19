from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.security import AuthNotConfigured, decode_access_token
from app.db.session import get_db
from app.models.auth import User
from app.schemas.auth import Role

Bearer = HTTPBearer(auto_error=False)
AuthConfig = Annotated[AuthSettings, Depends(get_auth_settings)]


@dataclass(frozen=True)
class Principal:
    id: int
    email: str
    role: Role
    token_version: int


def unauthorized() -> HTTPException:
    return HTTPException(
        401,
        detail="Invalid or expired credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(Bearer)],
    db: Annotated[Session, Depends(get_db)],
    config: AuthConfig,
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    try:
        user_id, version = decode_access_token(credentials.credentials, config)
    except AuthNotConfigured as exc:
        raise HTTPException(503, detail="Authentication is not configured") from exc
    except jwt.InvalidTokenError as exc:
        raise unauthorized() from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.token_version != version:
        raise unauthorized()
    return Principal(user.id, user.email, Role(user.role), version)


CurrentUser = Annotated[Principal, Depends(get_current_user)]


def require_writer(user: CurrentUser) -> Principal:
    if user.role not in {Role.ADMIN, Role.ANALYST}:
        raise HTTPException(403, detail="Analyst or administrator permission required")
    return user


def require_reviewer(user: CurrentUser) -> Principal:
    if user.role not in {Role.ADMIN, Role.REVIEWER}:
        raise HTTPException(403, detail="Reviewer or administrator permission required")
    return user


def require_admin(user: CurrentUser) -> Principal:
    if user.role != Role.ADMIN:
        raise HTTPException(403, detail="Administrator permission required")
    return user


def require_reporter(user: CurrentUser) -> Principal:
    if user.role == Role.VIEWER:
        raise HTTPException(403, detail="Report generation permission required")
    return user


Writer = Annotated[Principal, Depends(require_writer)]
Reviewer = Annotated[Principal, Depends(require_reviewer)]
Admin = Annotated[Principal, Depends(require_admin)]
Reporter = Annotated[Principal, Depends(require_reporter)]
