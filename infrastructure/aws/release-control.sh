#!/usr/bin/env bash
# Run only through the constrained release document (outer transfer.lock held).
set -euo pipefail
ROOT=/opt/ledgerworks
ENV_FILE="$ROOT/runtime.env"
RELEASES="$ROOT/releases"

safe_release() {
    [[ -n "$1" && "$1" == "$RELEASES/"* && -d "$1" ]] || return 1
    local sha="${1##*/}"
    [[ "$sha" =~ ^[0-9a-f]{40}$ && "$1" == "$RELEASES/$sha" ]]
}

pointer() {
    if [[ -L "$ROOT/$1" ]]; then
        readlink -f "$ROOT/$1"
    fi
}

restore() {
    local target="$1"
    safe_release "$target" || { echo "Invalid rollback target"; return 1; }
    local sha="${target##*/}"
    local file="$target/infrastructure/aws/compose.aws.yaml"
    # Retain previously built images: do not rebuild an old release using
    # mutable base image tags, and do not downgrade the database.
    docker image inspect "ledgerworks-backend:$sha" "ledgerworks-web:$sha" >/dev/null || {
        echo "Rollback refused: previous release images are missing"; return 1;
    }
    local -a compose=(docker compose --env-file "$ENV_FILE" -f "$file")
    export RELEASE_SHA="$sha"
    echo "Checking rollback compatibility with live PostgreSQL schema..."
    if ! "${compose[@]}" run --rm --no-deps --pull never --entrypoint python api -c '
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext
from app.db.session import engine
expected = set(ScriptDirectory.from_config(Config("alembic.ini")).get_heads())
with engine.connect() as connection:
    actual = set(MigrationContext.configure(connection).get_current_heads())
if expected != actual:
    raise SystemExit("Rollback refused: database revision differs from target image")
print("Database revision compatible")
'; then
        echo "Rollback refused: schema check failed; no automatic downgrade"
        return 1
    fi
    "${compose[@]}" stop gateway dispatcher worker web api || return 1
    "${compose[@]}" up -d --no-build --wait --wait-timeout 180 redis api worker dispatcher web gateway || return 1
    curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8080/health/ready || return 1
    echo
    ln -sfn "$target" "$ROOT/current"
    echo "ROLLBACK PASSED: $sha"
}

operation="${1:-}"
case "$operation" in
deploy)
    [[ "$#" == 6 ]] || { echo "Missing deployment identifiers"; exit 2; }
    target="$2"; shift 2
    safe_release "$target" || exit 2
    before="$(pointer current)"
    # The host deployer builds before stopping the old release and changes
    # current only after migration, real queue smoke and local health pass.
    if bash "$target/infrastructure/aws/host-deploy.sh" "${target##*/}" "$@"; then
        exit 0
    fi
    echo "Deployment failed; attempting guarded restoration of last successful release"
    if [[ -n "$before" ]]; then
        restore "$before" || echo "Automatic rollback could not complete; operator investigation required"
    else
        echo "No prior successful release to restore"
    fi
    # Even a successful restoration must leave the failed deployment red.
    exit 1
    ;;
rollback)
    [[ "$#" == 1 ]] || exit 2
    target="$(pointer previous)"
    before="$(pointer current)"
    safe_release "$target" && safe_release "$before" && [[ "$target" != "$before" ]] || {
        echo "No valid previous successful release"; exit 1;
    }
    restore "$target"
    ln -sfn "$before" "$ROOT/previous"
    ;;
*)
    echo "Usage: release-control.sh deploy TARGET BUCKET DB_HOST APP_SECRET_ARN PUBLIC_IP | rollback" >&2
    exit 2
    ;;
esac
