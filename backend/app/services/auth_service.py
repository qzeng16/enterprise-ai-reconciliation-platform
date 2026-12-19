from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.security import (
    DUMMY_HASH,
    PASSWORD_HASHER,
    hash_password,
    verify_password,
)
from app.models.auth import User
from app.schemas.auth import RegisterRequest, Role, UserUpdate
from app.services.audit import record_event

LOCK_AFTER = 5
LOCK_MINUTES = 15
ADMIN_LOCK = 72198354


class InvalidCredentials(ValueError):
    pass


class UserConflict(ValueError):
    pass


class UserNotFound(ValueError):
    pass


def register(db: Session, request: RegisterRequest) -> None:
    # A public signup never receives workspace access before admin approval.
    hashed = hash_password(request.password.get_secret_value())
    user_id = db.scalar(
        insert(User)
        .values(
            email=str(request.email).casefold(),
            password_hash=hashed,
            role=Role.VIEWER,
            is_active=False,
            token_version=0,
            failed_attempts=0,
        )
        .on_conflict_do_nothing(index_elements=["email"])
        .returning(User.id)
    )
    if user_id is not None:
        record_event(db, user_id, "USER_REGISTERED", "user", user_id)
    db.commit()


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(
        select(User)
        .where(User.email == email.casefold())
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        verify_password(password, DUMMY_HASH)
        db.rollback()
        raise InvalidCredentials()
    now = db.scalar(select(func.clock_timestamp()))
    if user.locked_until is not None and user.locked_until > now:
        verify_password(password, DUMMY_HASH)
        db.rollback()
        raise InvalidCredentials()
    if user.locked_until is not None:
        user.failed_attempts = 0
        user.locked_until = None
    valid = verify_password(password, user.password_hash)
    if not valid or not user.is_active:
        if user.is_active:
            user.failed_attempts += 1
            if user.failed_attempts >= LOCK_AFTER:
                user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                record_event(db, user.id, "LOGIN_LOCKED", "user", user.id)
            db.commit()
        else:
            db.rollback()
        raise InvalidCredentials()
    user.failed_attempts = 0
    user.locked_until = None
    if PASSWORD_HASHER.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    record_event(db, user.id, "LOGIN_SUCCEEDED", "user", user.id)
    db.commit()
    return user


def update_user(db: Session, actor_id: int, user_id: int, body: UserUpdate) -> User:
    # Serialize admin changes and recheck the caller after acquiring the lock.
    db.execute(select(func.pg_advisory_xact_lock(ADMIN_LOCK)))
    actor = db.get(User, actor_id, populate_existing=True)
    if actor is None or not actor.is_active or actor.role != Role.ADMIN:
        raise UserConflict("Administrator access changed")
    if actor_id == user_id:
        raise UserConflict(
            "Administrators cannot change their own role or active state"
        )
    user = db.get(User, user_id, populate_existing=True)
    if user is None:
        raise UserNotFound("User not found")
    if user.role == body.role and user.is_active == body.is_active:
        db.rollback()
        return user
    before = {"role": user.role, "is_active": user.is_active}
    user.role = body.role
    user.is_active = body.is_active
    user.token_version += 1
    user.failed_attempts = 0
    user.locked_until = None
    record_event(
        db,
        actor_id,
        "USER_ACCESS_CHANGED",
        "user",
        user_id,
        {"before": before, "after": body.model_dump(mode="json")},
    )
    db.commit()
    return user


def revoke_tokens(db: Session, user_id: int, version: int) -> User:
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active or user.token_version != version:
        db.rollback()
        raise InvalidCredentials()
    user.token_version += 1
    record_event(db, user_id, "LOGOUT_ALL", "user", user_id)
    db.commit()
    return user


def change_password(
    db: Session, user_id: int, version: int, current: str, new: str
) -> None:
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        user is None
        or not user.is_active
        or user.token_version != version
        or not verify_password(current, user.password_hash)
    ):
        db.rollback()
        raise InvalidCredentials()
    user.password_hash = hash_password(new)
    user.token_version += 1
    record_event(db, user_id, "PASSWORD_CHANGED", "user", user_id)
    db.commit()


def create_initial_admin(db: Session, email: str, password: str) -> User:
    db.execute(select(func.pg_advisory_xact_lock(ADMIN_LOCK)))
    if db.scalar(
        select(User.id).where(User.role == Role.ADMIN, User.is_active).limit(1)
    ):
        raise UserConflict("An active administrator already exists")
    if db.scalar(select(User.id).where(User.email == email.casefold())) is not None:
        raise UserConflict("Choose an email that has not already registered")
    user = User(
        email=email.casefold(),
        password_hash=hash_password(password),
        role=Role.ADMIN,
        is_active=True,
        token_version=0,
        failed_attempts=0,
    )
    db.add(user)
    db.flush()
    record_event(db, user.id, "ADMIN_BOOTSTRAPPED", "user", user.id)
    db.commit()
    return user
