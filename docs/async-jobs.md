# Durable asynchronous processing

## Local development

Redis and Celery distribute work without putting business document contents in
the queue. PostgreSQL is the authority for job state and the artifact stores.
The standalone queue Compose file avoids modifying the existing PostgreSQL
configuration. Both databases listen on loopback for local development.

From the repository root:

```bash
docker compose up -d --wait postgres
docker compose -f compose.queue.yaml up -d --wait redis
cd backend
python -m pip install -r requirements-queue.txt
python -m scripts.prepare_jobs_migration
python -m ruff check --select I --fix app/models/__init__.py
python -m alembic upgrade head
python -m pytest -q --tb=short
python -m scripts.smoke_queue
```

The smoke script uses an isolated temporary Celery queue and starts its own
worker. It uploads synthetic CSVs, publishes a job to Redis, waits for the
worker to process it, verifies 13 invoices / 6 matched / 7 anomalies in
PostgreSQL, then stops its worker and removes its own test resources.
The smoke test makes no external LLM requests.

For continued development, keep the API, worker and dispatcher running in
three terminals (activate the project virtual environment and work from
backend in each):

```bash
python -m uvicorn app.main:app --reload
```

```bash
python -m celery -A app.tasks.celery_app:celery_app worker --pool=solo --concurrency=1 --loglevel=INFO
```

```bash
python -m scripts.dispatch_jobs --watch
```

The solo worker is suitable for local development on macOS. On Linux use a
prefork pool with a controlled concurrency; the 240-second hard task limit
requires a pool that implements time limits. The local solo pool does not
enforce the hard limit. The dispatcher is a separate process so it can recover
missed dispatches when the broker becomes available again.

Defaults in the root ignored .env are REDIS_URL=redis://127.0.0.1:6380/0,
QUEUE_NAME=reconciliation.jobs, JOB_MAX_ATTEMPTS=3,
JOB_RETRY_BASE_SECONDS=5 and JOB_POLL_SECONDS=5. API, worker and dispatcher
must use the same PostgreSQL database, queue settings and file storage.
Remote workers require shared object storage; that is planned for deployment.
LLM jobs still require explicit AI opt-in.

Stop the local Redis service using
`docker compose -f compose.queue.yaml stop`. Do not delete the volume if
pending queue messages must be retained. PostgreSQL state survives Redis loss.

## REST API

Relative to /api/v1:

| Endpoint | Purpose |
|---|---|
| POST /jobs | Submit a background job (202 new, 200 identical existing) |
| GET /jobs | List jobs; filter by status and kind; offset and limit |
| GET /jobs/{id} | Poll durable job state and result resource |
| POST /jobs/{id}/retry | Explicitly retry a terminal FAILED job (202) |

Example requests (replace IDs with existing resources):

```json
{"kind":"EXTRACT","document_id":42}
{"kind":"RECONCILE","document_ids":[1,2,3,4]}
{"kind":"EXPLAIN","anomaly_id":17}
```

The API validates the request structure immediately. Business checks occur in
the worker; missing resources, invalid documents and rejected PDF candidates
produce terminal FAILED jobs. A successful job result contains resource_type
and resource_id for the existing extraction, reconciliation or explanation API.
An extracted PDF still requires the human approval endpoint before reconciliation.
Uploads and direct synchronous endpoints are preserved for compatibility;
the frontend will use the asynchronous job API for processing. Do not invoke
both modes for the same paid AI operation.

## State machine

- PENDING: durably created; may be waiting for Redis publication or worker claim.
- RUNNING: an attempt holds a unique lease token and expiry.
- RETRY_WAIT: transient failure; due time obeys exponential backoff.
- SUCCEEDED: result resource reference persisted.
- FAILED: permanent failure or exhausted retry budget.

An explicit manual retry transitions FAILED to PENDING, resets the current
attempt budget and preserves total attempts and manual retry count.
Other states cannot be manually retried. Errors exposed to the caller are
sanitized; no private provider response or document data is logged.

## Delivery and recovery semantics

The processing_jobs row is a lightweight transactional outbox. The API commits
the row before best-effort publication. Dispatcher selects due work with
FOR UPDATE SKIP LOCKED and makes a 60-second dispatch reservation in the database
before publishing outside that transaction. If Redis is unavailable, publication
is lost, or a process crashes between commit and publish, the reservation expires
and the dispatcher retries. Broker failures do not consume execution attempts.
Repeated reservations can produce duplicate messages.

A worker claims the row with a row lock, increments execution attempts, records
a 300-second lease and releases the transaction before processing. Duplicate
deliveries during a valid lease or after terminal completion do not execute.
Late acknowledgments and a 600-second Redis visibility timeout complement the
database state. An expired lease is recovered by the dispatcher or a redelivery;
an exhausted lease fails terminally. The token fences stale status updates.
Celery results are disabled because PostgreSQL owns the status and result link.

A transient network/provider error (429, 5xx, transport exception) or database
connection error is retried with durable backoff up to the configured budget.
Invalid inputs, disabled AI, provider authentication errors, invalid LLM
outputs and unexpected errors are terminal. Retries are dispatched from the
database rather than independently scheduled by Celery.

A crash between artifact commit and job completion can be recovered because
the existing reconciliation and AI services deduplicate persisted artifacts.
This is at-least-once delivery and idempotent persisted results, NOT exactly-once
execution. A provider call that succeeded but did not persist its response
may be billed again after recovery. An expired long-running worker may also
overlap a replacement worker, particularly in the solo pool. The lease fences
job state updates, not external provider calls.

The dispatcher must be running to recover lost or delayed jobs reliably. Large
backlogs, failover, per-attempt history and heartbeat-based lease extension
are future reliability work. Redis AOF is enabled for local persistence; the
durable job table is the source of truth.

Reference: [Celery Redis broker](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html)
and [Celery task acknowledgments and retries](https://docs.celeryq.dev/en/stable/userguide/tasks.html).
