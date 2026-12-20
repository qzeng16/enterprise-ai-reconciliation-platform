#!/usr/bin/env bash
# Smoke test the isolated Compose stack without paid AI or user data.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
compose=(docker compose --env-file .env.stack -f compose.stack.yaml)

# Use the observed container binding, not shell evaluation of secrets.
binding="$("${compose[@]}" port web 8080)"
if [[ "$binding" != 127.0.0.1:* ]]; then
    echo "Expected a loopback-only web binding" >&2
    exit 1
fi
port="${binding##*:}"
if [[ ! "$port" =~ ^[0-9]+$ ]]; then echo "Invalid web port" >&2; exit 1; fi
url="http://127.0.0.1:$port"
"${compose[@]}" ps
curl -fsS "$url/" | grep -q 'LedgerWorks'
curl -fsS "$url/health/ready"
echo
# Authentication must remain enforced through the reverse proxy.
status="$(curl -sS -o /dev/null -w '%{http_code}' "$url/api/v1/documents")"
if [[ "$status" != 401 ]]; then
    echo "Expected HTTP 401 from protected API, got $status" >&2
    exit 1
fi
"${compose[@]}" exec -T api python -m alembic current
# Confirm the deployed worker (not only the smoke test's private worker) answers.
worker_ready=false
for attempt in 1 2 3 4 5; do
    if "${compose[@]}" exec -T api python -m celery -A app.tasks.celery_app:celery_app inspect ping --timeout 5; then
        worker_ready=true
        break
    fi
    sleep 2
done
if [[ "$worker_ready" != true ]]; then echo "Worker did not respond" >&2; exit 1; fi
"${compose[@]}" exec -T api python -m scripts.smoke_queue --timeout 60
echo "STACK SMOKE PASSED: frontend, proxy, authentication, migrations and real queue."
