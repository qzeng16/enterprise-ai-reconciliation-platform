#!/usr/bin/env bash
# Start one local development stack; Ctrl+C stops only processes started here.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  echo "Missing project virtual environment: $PY" >&2
  exit 1
fi
if [[ ! -f "$ROOT/frontend/node_modules/vite/bin/vite.js" ]]; then
  echo "Run npm ci in frontend first." >&2
  exit 1
fi
# Do not kill an existing process or accidentally point the UI at an old API.
"$PY" - <<'PY'
import socket
for port in (8000, 5173):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as exc:
            raise SystemExit(f"Port {port} is already in use. Stop your previous local server first.") from exc
PY
cd "$ROOT"
docker compose up -d --wait postgres
docker compose -f compose.queue.yaml up -d --wait redis

pids=()
cleanup() {
  set +u
  for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
  for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(cd "$ROOT/backend" && exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000) & pids+=("$!")
(cd "$ROOT/backend" && exec "$PY" -m celery -A app.tasks.celery_app:celery_app worker --pool=solo --concurrency=1 --loglevel=INFO) & pids+=("$!")
(cd "$ROOT/backend" && exec "$PY" -m scripts.dispatch_jobs --watch) & pids+=("$!")
(cd "$ROOT/frontend" && exec node node_modules/vite/bin/vite.js) & pids+=("$!")

for attempt in {1..30}; do
  for pid in "${pids[@]}"; do kill -0 "$pid" 2>/dev/null || { echo "A service exited during startup." >&2; exit 1; }; done
  if curl -fsS http://127.0.0.1:8000/health/ready >/dev/null 2>&1 &&
     curl -fsS http://127.0.0.1:5173/ >/dev/null 2>&1; then
    echo "Frontend: http://127.0.0.1:5173"
    echo "API:      http://127.0.0.1:8000/docs"
    echo "Ctrl+C stops the API, worker, dispatcher and frontend. Docker data services stay up."
    break
  fi
  if [[ "$attempt" == 30 ]]; then echo "Readiness check timed out." >&2; exit 1; fi
  sleep 1
done
# Supervise without wait -n (not available in macOS's system Bash).
while true; do
  for pid in "${pids[@]}"; do kill -0 "$pid" 2>/dev/null || { echo "A local service exited." >&2; exit 1; }; done
  sleep 2
done
