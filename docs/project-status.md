# Project Status

## Current Phase

Phase 4 - Cloud infrastructure and DevOps.

## Completed

- Business scenario definition.
- Functional and non-functional requirements.
- Initial system architecture.
- MVP scope and technology selection.
- Local development environment verification.
- Local project and Git initialization.
- Initial GitHub push and project documentation.
- Step 1.1 - FastAPI configuration, liveness and application info.
- Step 1.2 - PostgreSQL connection, sessions and readiness checks.
- Step 1.3 - Eight business tables at Alembic revision `155a78e36ecf`.
- Step 1.4 - 27 tests passed on macOS with one deprecation warning.
  The sample purchase order upload returned HTTP 201 and PARSED. The preview
  showed three lines for PO-1001 (laptop, monitor and keyboard).

- Step 1.5 - 33 tests passed on macOS with one deprecation warning.
  Reproducible synthetic three-way matching fixtures cover ten scenarios.
  The expected labels remain separate from application input.

- Step 1.6 - 74 tests passed on macOS with one deprecation warning.
  Typed input normalization and validation endpoint are implemented.

- Step 1.7 - 97 tests passed on macOS with one deprecation warning.
  Deterministic three-way reconciliation and synthetic evaluation are implemented.
  See [the reconciliation contract](reconciliation.md).

- Step 1.8 - 118 tests passed on macOS with one deprecation warning.
  PostgreSQL reconciliation snapshots, REST APIs and integration tests are implemented.
  See [the reconciliation API](reconciliation-api.md).

- Step 2.1 - 148 tests passed on macOS with one deprecation warning.
  PDF extraction, structured provider responses, evidence validation,
  manual extraction approval and AI anomaly hypotheses are implemented.
  See [the AI workflow](ai-workflow.md).

- Step 2.2 - 168 tests passed on macOS with one deprecation warning.
  The real queue smoke test passed through Redis, Celery and PostgreSQL
  (13 invoices, 6 matched, 7 anomalous). See [async jobs](async-jobs.md).

- Step 3.1 - 201 tests passed on macOS with one deprecation warning.
  Authentication, account approval, RBAC, audit events, anomaly reviews
  and immutable reports are implemented. See [authentication and review](auth-and-review.md).

- Step 3.2 - The user successfully logged in on macOS and completed Run #69
  with 13 submissions, 6 matched, 7 exceptions and 7 findings. An invalid
  document classification was rejected by the worker before the corrected
  inputs succeeded. The independent browser workflow also passed.
  See [web workspace](frontend.md).

## Current Task

Step 4.1 - Containerization, local deployment verification, S3 storage
adapter and GitHub Actions CI. The independent environment passed 218
backend tests and the real queue smoke. S3 tests are SDK-stubbed.
Docker builds and GitHub Actions execution require local/CI verification.
See [containerization and CI](container-and-ci.md).

## Development Roadmap

- [x] Phase 0: Planning and initialization
- [x] Phase 1: Backend and database
- [x] Phase 2: AI and asynchronous processing
- [x] Phase 3: Frontend and authentication
- [ ] Phase 4: Cloud infrastructure and CI/CD
- [ ] Phase 5: Production reliability
- [ ] Phase 6: Evaluation and portfolio

## Known Issues and Technical Debt

- Local testing only. Public deployment requires HTTPS, network-level rate
  limiting, request body limits and a security review.
- Authentication is designed for one approved company workspace; tenant
  isolation, SSO, MFA, account recovery and tamper-proof auditing are deferred.
- CSV processing is synchronous. File bytes are capped at 20 MiB in the
  application after multipart parsing. Previews recheck the stored checksum.
- Files are retained when a database commit outcome is uncertain. Orphan
  recovery and duplicate handling remain open.
- The test client still emits an HTTPX deprecation warning.
- Frontend session tokens are kept in memory; page reload requires sign-in.
- Dependency lock and production build have been validated; the browser
  reconciliation workflow completed on macOS. Full CI is pending.
- The local stack is isolated. Live S3, RDS, HTTPS and cloud deployment
  require cost/security approval and deployment verification.
- Cloud infrastructure has not been provisioned.
- Performance targets have not been measured.
- The reconciliation workflow persists run-scoped normalized records, not
  authoritative business master tables. ERP/master-data integration is pending.
- Background jobs have durable status and recovery. Direct synchronous endpoints
  remain for compatibility; do not invoke both for the same paid operation.
  Provider calls may be repeated after an ambiguous failure. Per-attempt history
  and heartbeat lease renewal are deferred.
- Digital PDF extraction requires manual acceptance. OCR, malicious PDF isolation and
  live-model quality measurements are pending.
- Successful AI usage is recorded; failed-call usage and pricing telemetry are pending.

## Verified Local Environment

- macOS 15.7.9
- Architecture: x86_64
- Python 3.13.17
- Node.js 26.15.0
- Docker 29.6.1
- Docker Compose 5.3.0

## Next Task

Verify the local container stack and GitHub Actions run. Then plan and
configure a low-cost AWS deployment with explicit cost/security approval,
HTTPS, deployment verification and rollback.
