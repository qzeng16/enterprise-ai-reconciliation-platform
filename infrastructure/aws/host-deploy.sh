#!/usr/bin/env bash
# Executed as root by SSM. Arguments contain identifiers, never passwords.
set -euo pipefail
umask 077
export AWS_PAGER=""
export AWS_DEFAULT_REGION=us-east-2
export COMPOSE_PARALLEL_LIMIT=1
ROOT=/opt/ledgerworks
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SHA="$1"; BUCKET="$2"; DB_HOST="$3"; SECRET_ARN="$4"; PUBLIC_IP="$5"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]]
[[ "$DIR" == "$ROOT/releases/$SHA" ]]
install -d -m 700 "$ROOT"
exec 9>"$ROOT/deploy.lock"
flock -n 9 || { echo "Another deployment is running."; exit 1; }
install -d -m 700 /var/log/ledgerworks
LOG=/var/log/ledgerworks/deploy.log
: > "$LOG"
chmod 600 "$LOG"
# Full build output stays on the server; no credentials are echoed.
trap 'echo "Deployment failed. Inspect /var/log/ledgerworks/deploy.log via SSM." >&2' ERR
echo "Installing Docker runtime..."
if ! command -v docker >/dev/null; then
    dnf install -y docker >> "$LOG" 2>&1
fi
systemctl enable --now docker >> "$LOG" 2>&1
if ! docker compose version >/dev/null 2>&1; then
    # Official Compose standalone CLI plugin. Use a fixed release and verify
    # its published checksum before installing.
    VERSION=v5.6.1
    BASE="https://github.com/docker/compose/releases/download/$VERSION"
    TMP="$(mktemp -d)"
    curl -fsSL --retry 3 "$BASE/docker-compose-linux-x86_64" -o "$TMP/docker-compose-linux-x86_64"
    curl -fsSL --retry 3 "$BASE/docker-compose-linux-x86_64.sha256" -o "$TMP/checksum"
    EXPECTED="$(awk 'NR==1{print $1}' "$TMP/checksum")"
    [[ "$EXPECTED" =~ ^[0-9a-fA-F]{64}$ ]]
    printf '%s  %s\n' "$EXPECTED" "$TMP/docker-compose-linux-x86_64" | sha256sum -c -
    install -D -m 755 "$TMP/docker-compose-linux-x86_64" /usr/local/lib/docker/cli-plugins/docker-compose
    rm -rf "$TMP"
fi
docker compose version
buildx_version="$(docker buildx version 2>/dev/null | awk '{print $2}' || true)"
buildx_version="${buildx_version#v}"
buildx_version="${buildx_version%%-*}"

if [[ ! "$buildx_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ||
      "$(printf '%s\n' 0.17.0 "$buildx_version" | sort -V | head -n 1)" != "0.17.0" ]]; then
    VERSION=v0.31.1
    BIN="buildx-$VERSION.linux-amd64"
    BASE="https://github.com/docker/buildx/releases/download/$VERSION"
    TMP="$(mktemp -d)"
    curl -fsSL --retry 3 "$BASE/$BIN" -o "$TMP/$BIN"
    curl -fsSL --retry 3 "$BASE/checksums.txt" -o "$TMP/checksums.txt"
    EXPECTED="$(awk -v name="$BIN" '$2==name || $2=="*"name {print $1; exit}' "$TMP/checksums.txt")"
    [[ "$EXPECTED" =~ ^[0-9a-fA-F]{64}$ ]]
    printf '%s  %s\n' "$EXPECTED" "$TMP/$BIN" | sha256sum -c -
    install -D -m 755 "$TMP/$BIN" /usr/local/lib/docker/cli-plugins/docker-buildx
    rm -rf "$TMP"
fi
docker buildx version
# Two GiB encrypted-EBS-backed swap, useful during npm/pip image builds.
if ! swapon --show=NAME --noheadings | grep -q '^/opt/ledgerworks/swapfile$'; then
    if [[ ! -f "$ROOT/swapfile" ]]; then
        dd if=/dev/zero of="$ROOT/swapfile" bs=1M count=2048 status=none
        chmod 600 "$ROOT/swapfile"
        mkswap "$ROOT/swapfile" >> "$LOG"
    fi
    swapon "$ROOT/swapfile"
fi
grep -Fq "$ROOT/swapfile none swap sw 0 0" /etc/fstab || printf '%s\n' "$ROOT/swapfile none swap sw 0 0" >> /etc/fstab
curl -fsSL --retry 3 https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o "$ROOT/rds-ca.pem"
chmod 644 "$ROOT/rds-ca.pem"

# Runtime secrets on root-only encrypted disk; preserve JWT key on deploys.
# Master DB secret is never sent to or read from the instance.
python3 - "$ROOT" "$BUCKET" "$DB_HOST" "$SECRET_ARN" "$PUBLIC_IP" <<'PY'
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

root, bucket, host, arn, ip = sys.argv[1:]
root = Path(root)
data = json.loads(subprocess.check_output([
    "aws", "--region", "us-east-2", "--no-cli-pager", "secretsmanager",
    "get-secret-value", "--secret-id", arn, "--query", "SecretString", "--output", "text"
], text=True))
assert data["username"] == "ledgerapp"
password = data["password"]
assert re.fullmatch(r"[A-Za-z0-9]{48}", password)
jwt = root / "jwt.key"
if not jwt.exists():
    fd = os.open(jwt, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(secrets.token_hex(32))
values = {
    "POSTGRES_HOST": host,
    "POSTGRES_PASSWORD": password,
    "JWT_SECRET": jwt.read_text().strip(),
    "S3_BUCKET": bucket,
    "PUBLIC_IP": ip,
}
temp = root / "runtime.env.new"
fd = os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
with os.fdopen(fd, "w") as file:
    for key, value in values.items():
        if not re.fullmatch(r"[A-Za-z0-9.:-]+", value):
            raise SystemExit("Unsafe runtime configuration value")
        file.write(f"{key}={value}\n")
temp.replace(root / "runtime.env")
PY

export RELEASE_SHA="$SHA"
compose() {
    docker compose --env-file "$ROOT/runtime.env" -f "$DIR/infrastructure/aws/compose.aws.yaml" "$@"
}
echo "Building application images (first build may take several minutes)..."
compose build api web >> "$LOG" 2>&1
echo "Preparing database and Redis..."
# Keep any previous release untouched until the new image build succeeds.
PREVIOUS=""
if [[ -L "$ROOT/current" ]]; then
    PREVIOUS="$(readlink -f "$ROOT/current")"
fi
# No mixed-version worker may be active during schema migration.
compose stop gateway dispatcher worker web api >> "$LOG" 2>&1
compose up -d --wait --wait-timeout 90 redis >> "$LOG" 2>&1
compose run --rm migrate >> "$LOG" 2>&1
compose up -d --wait --wait-timeout 180 api worker web >> "$LOG" 2>&1
echo "Verifying real S3, RDS and Redis/Celery reconciliation..."
# Dispatcher is deliberately stopped so it cannot race with this isolated
# smoke job. No paid AI requests are made.
compose exec -T api python -m scripts.smoke_queue --timeout 120 >> "$LOG" 2>&1
grep 'REAL QUEUE SMOKE PASSED' "$LOG" | tail -1
compose up -d --wait --wait-timeout 180 dispatcher gateway >> "$LOG" 2>&1
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8080/health/ready
echo
if [[ -n "$PREVIOUS" && "$PREVIOUS" != "$DIR" ]]; then
    ln -sfn "$PREVIOUS" "$ROOT/previous"
fi
ln -sfn "$DIR" "$ROOT/current"
echo "HOST DEPLOYMENT PASSED: $SHA"
