"""Argon2id hashing and short-lived, explicitly validated JWT access tokens."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type

from app.core.auth_config import AuthSettings
from app.models.auth import User

PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)
# Used for comparable work when an email does not exist; never a usable account.
DUMMY_HASH = PASSWORD_HASHER.hash(str(uuid4()))
ISSUER = "enterprise-reconciliation"
AUDIENCE = "enterprise-reconciliation-api"


class AuthNotConfigured(RuntimeError):
    pass


def signing_key(settings: AuthSettings) -> str:
    secret = settings.jwt_secret
    if secret is None or len(secret.get_secret_value().encode()) < 32:
        raise AuthNotConfigured("Configure a random JWT_SECRET of at least 32 bytes")
    return secret.get_secret_value()


def hash_password(value: str) -> str:
    return PASSWORD_HASHER.hash(value)


def verify_password(value: str, hashed: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(hashed, value)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(user: User, settings: AuthSettings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user.id),
            "ver": user.token_version,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + timedelta(minutes=settings.jwt_access_minutes),
            "jti": str(uuid4()),
        },
        signing_key(settings),
        algorithm="HS256",
    )


def decode_access_token(token: str, settings: AuthSettings) -> tuple[int, int]:
    if len(token) > 4096:
        raise jwt.InvalidTokenError("Oversized access token")
    claims = jwt.decode(
        token,
        signing_key(settings),
        algorithms=["HS256"],
        issuer=ISSUER,
        audience=AUDIENCE,
        options={"require": ["sub", "ver", "iss", "aud", "iat", "exp", "jti"]},
    )
    try:
        user_id = int(claims["sub"])
        version = claims["ver"]
        if not 1 <= user_id <= 2_147_483_647 or type(version) is not int or version < 0:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError("Invalid access token claims") from exc
    return user_id, version
