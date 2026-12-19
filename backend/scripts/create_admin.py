"""Interactive one-time administrator bootstrap (never accepts CLI passwords)."""

from getpass import getpass

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.auth import User
from app.schemas.auth import Role
from app.services.auth_service import UserConflict, create_initial_admin


def main():
    with SessionLocal() as db:
        exists = db.scalar(
            select(User.id).where(User.role == Role.ADMIN, User.is_active).limit(1)
        )
        if exists:
            print("An active administrator already exists. No account was changed.")
            return
    email = input("Administrator email (e.g. admin@example.com): ").strip()
    minimum = 8 if settings.app_env.lower() in {"development", "dev", "local"} else 15
    password = getpass(f"Choose a unique password ({minimum}-128 characters): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords did not match; run again")
    try:
        email = TypeAdapter(EmailStr).validate_python(email)
        if not minimum <= len(password) <= 128:
            raise SystemExit(f"Password must have {minimum}-128 characters")
    except ValidationError:
        raise SystemExit("Invalid email or password policy; run again") from None
    try:
        with SessionLocal() as db:
            user = create_initial_admin(
                db, str(email), password
            )
            print(f"Administrator created (user ID {user.id}).")
    except UserConflict as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
