"""Create isolated development-stack credentials without printing secrets."""

import os
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env.stack"


def main() -> None:
    if ENV_PATH.exists():
        if ENV_PATH.is_symlink() or not ENV_PATH.is_file():
            raise SystemExit("Refusing unexpected .env.stack path")
        if ENV_PATH.stat().st_mode & 0o077:
            raise SystemExit("Run chmod 600 .env.stack before using existing credentials")
        print("Existing .env.stack retained; database credentials unchanged.")
        return

    result = subprocess.run(
        ["git", "check-ignore", "-q", "--", ".env.stack"], cwd=ROOT, check=False
    )
    if result.returncode != 0:
        raise SystemExit("Refusing to write credentials to a path not ignored by Git")

    lines = [
        "STACK_POSTGRES_USER=ledgerworks",
        "STACK_POSTGRES_DB=ledgerworks",
        f"STACK_POSTGRES_PASSWORD={secrets.token_hex(24)}",
        f"STACK_JWT_SECRET={secrets.token_urlsafe(48)}",
        "STACK_WEB_PORT=8080",
    ]
    fd = os.open(ENV_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")
    print("Created private .env.stack (mode 0600). No cloud resources were created.")


if __name__ == "__main__":
    main()
