# Reliability and operations

## Verified baseline

The Phase 4 GitHub Actions run for commit `a7d71d2` completed in 3m 33s:
backend, frontend (22/22 tests), container integration smoke and AWS deployment
all passed. The user subsequently reported the rollback/redeployment step
complete; retain the workflow log as separate evidence of the restored release.
The cloud demo runs on a single EC2 instance, with private S3 and RDS, Redis
and Celery. AI is disabled in the cloud demo pending provider-cost approval.

## Observability

- API requests emit single-line JSON events with a generated request ID, route
  template, method, status and elapsed time. Successful responses and handled
  errors carry the same X-Request-ID. Unmatched routes use a fixed label.
  Probe and operations snapshot traffic is excluded from API statistics.
- Worker events include job ID, operation kind, attempt, elapsed time and
  finalization outcome. A stale lease may not finalize a job.
- Dispatcher events include successful/failed publication counts. LLM adapter
  events include elapsed time, token usage on successful calls, and safe error
  classes on failure. Event fields are allowlisted; do not log payloads,
  document bytes, raw URL queries, passwords, JWTs or provider response bodies.
  Default API and Nginx request-line access logs are disabled in containers.
  Third-party exception/error logs are not guaranteed to be fully redacted.
- `GET /api/v1/ops/metrics` requires an active ADMIN token. It exposes aggregate
  API latency and error counts, durable job status and failure metrics, expired
  leases, default-priority Redis queue depth, database status and stored AI
  usage/latency metrics. It does not expose user identities or job payloads.
- The API rolling sample is 300 seconds with an 8192-request cap; capped samples
  are explicitly flagged. Request counters reset when the single Uvicorn process
  restarts. Redis depth counts the default priority list, not all outstanding
  or unacknowledged jobs. The authoritative job backlog comes from PostgreSQL.
  Job terminal outcomes and mean final-attempt/end-to-end durations cover 24h.
  Manual retries may change terminal outcomes; this is a snapshot, not an
  immutable historical event ledger.
- Optional `AI_COST_RATES_JSON` is a JSON object keyed by provider model,
  each with `input_per_million_usd` and `output_per_million_usd`.
  If rates are omitted or invalid, estimated cost remains null. Supply current
  verified rates before enabling paid inference. Estimates cover persisted
  artifact usage only, do not apply prompt-cache discounts, and do not represent
  the billed total; failed calls and duplicate provider attempts may not be
  reflected. No model pricing is hardcoded.

## Operator checks and alerting

From the local backend directory, using the project virtual environment:

```bash
python -m scripts.ops_check --url https://YOUR_PUBLIC_IP
python -m scripts.ops_check --url https://YOUR_PUBLIC_IP --watch 30
```

The administrator password is read without terminal echo; no credentials are
saved. Stop watch mode with Ctrl+C. The check verifies public HTTPS, readiness,
authorization and the metrics snapshot. The short-lived JWT expires, so
restart the monitor and authenticate again when needed. The script uses verified
TLS and does not follow redirects.

Alert thresholds are proposed demo thresholds, not measured SLOs:

| Signal | Threshold |
| --- | --- |
| Redis | connection failed |
| Expired job leases | > 0 |
| Due jobs | >= 20 |
| Oldest due job | >= 120 seconds |
| 24-hour job failure rate | >= 20% with at least 5 terminal jobs |
| API 5xx rate | >= 5% with at least 20 sampled requests |
| API p95 latency | >= 1000 ms with at least 20 sampled requests |

A one-shot check exits 0 with no alerts, 2 for thresholds exceeded, or 1 for
availability/authentication/check errors. Watch mode prints alerts to the
terminal; it is not a permanently running cloud collector or email/pager
notification system.

Use the existing AWS CloudWatch standard EC2 CPU and RDS CPU, connections,
available memory and storage metrics. See
[Amazon RDS monitoring](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/monitoring-cloudwatch.html)
and the EC2 Monitoring tab. No paid custom metrics, CloudWatch Logs ingestion,
SNS, enhanced monitoring or new compute/storage resources are enabled here.
In the EC2 SSM shell, run:

```bash
sudo bash /opt/ledgerworks/current/infrastructure/aws/ops-host.sh
sudo docker logs --tail 100 ledgerworks-cloud-api-1
sudo docker logs --tail 100 ledgerworks-cloud-worker-1
sudo docker logs --tail 100 ledgerworks-cloud-dispatcher-1
```

The host script shows uptime/load, available RAM, disk space, container CPU
and memory usage, and local readiness. Container log rotation from the
existing cloud Compose file is retained. Avoid printing complete docker
inspect output, environment variables, database secrets or JWTs.

## Bounded load and fault tests

From the backend directory, after deploying this version:

```bash
python -m scripts.ops_check --url https://YOUR_PUBLIC_IP --load \
    --requests 90 --concurrency 4 --output ../evaluation/reliability-cloud.json
```

This performs only read requests to application info, readiness and document
listing after one administrator login. It records actual status counts,
successful request latency percentiles, wall time and throughput; failures
are reported separately. This is a small baseline, not a saturation benchmark,
document-processing throughput test or production capacity claim. Output is
created exclusively so existing measured evidence is not silently overwritten.
No real business data or model calls are required.

On the local development PostgreSQL and Redis stack, with no active local
dispatcher, run:

```bash
python -m pytest -q --tb=short
python -m scripts.smoke_queue --timeout 60 --recover-expired-lease
```

The smoke test creates its own synthetic inputs, simulates a worker loss by
expiring only its own job lease, then publishes through real Redis and runs
a real Celery worker. It must complete with two attempts, reject a stale
worker's finalization, and retain the expected 13 invoices, 6 matches and
7 anomalies. This is accelerated lease fault injection, not an actual outage
of production Redis or a test of physical instance failure. No live LLM calls
or production jobs are affected. Existing integration tests also exercise
broker-publication failure, retry budgets and duplicate submissions.

## Troubleshooting runbook

| Symptom | Investigation |
| --- | --- |
| HTTPS not ready | Check public TLS, gateway/web/API health and database connectivity. Do not bypass TLS. |
| High API p95 or error rate | Use generated request IDs and safe structured events, inspect host CPU/RAM and DB metrics. |
| Redis unavailable or a growing backlog | Check Redis and dispatcher logs; inspect durable pending jobs and expired leases. |
| Failed job | Inspect sanitized error code, source validity and provider availability. Retry only an eligible failed job, not a permanent invalid input. |
| Disk near full | Check host disk and Docker usage; preserve active and previous release images. Do not prune all images or remove volumes. |
| Failed deployment | Inspect Actions and SSM command output. Roll back only to a database-compatible previous release. |

Availability remains single-instance, without distributed metrics collection,
external paging, tested disaster recovery or high availability. Add central
metrics, alert routing, backup restoration drills, retention and query indexes
as requirements and budget justify them.
