"""Create a random local signing key without displaying or committing it."""

import os
import secrets
import subprocess

from app.core.auth_config import auth_settings
from app.core.config import PROJECT_ROOT
from app.core.security import AuthNotConfigured, signing_key


def main() -> None:
    try:
        signing_key(auth_settings)
        print("JWT signing key already configured.")
        return
    except AuthNotConfigured:
        if auth_settings.jwt_secret is not None:
            raise SystemExit("Configured JWT_SECRET is too short; replace it securely")
    path = PROJECT_ROOT / ".env.auth"
    if path.exists():
        raise SystemExit(
            "Existing .env.auth has no usable JWT_SECRET; inspect it locally"
        )
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--", ".env.auth"], cwd=PROJECT_ROOT, check=False
    )
    if ignored.returncode != 0:
        raise SystemExit("Refusing to create a key file that is not ignored by Git")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(f"JWT_SECRET={secrets.token_urlsafe(48)}\n")
    print("Generated a private JWT signing key in ignored .env.auth.")


if __name__ == "__main__":
    main()
