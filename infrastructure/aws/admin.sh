#!/usr/bin/env bash
# Run interactively through an SSM shell as root.
set -euo pipefail
ROOT=/opt/ledgerworks
DIR="$(readlink -f "$ROOT/current")"
export RELEASE_SHA="${DIR##*/}"
docker compose --env-file "$ROOT/runtime.env" -f "$DIR/infrastructure/aws/compose.aws.yaml" exec api python -m scripts.create_admin
