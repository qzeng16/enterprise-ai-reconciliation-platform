# Project Status

## Current Phase

Phase 2 - AI workflow and asynchronous processing.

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

## Current Task

Step 2.2 - Verify durable processing jobs, Redis/Celery worker, dispatcher,
retries, idempotent claims and recovery. See [async jobs](async-jobs.md).

## Development Roadmap

- [x] Phase 0: Planning and initialization
- [x] Phase 1: Backend and database
- [ ] Phase 2: AI and asynchronous processing
- [ ] Phase 3: Frontend and authentication
- [ ] Phase 4: Cloud infrastructure and CI/CD
- [ ] Phase 5: Production reliability
- [ ] Phase 6: Evaluation and portfolio

## Known Issues and Technical Debt

- Local testing only. Authentication and request body limits are pending.
- CSV processing is synchronous. File bytes are capped at 20 MiB in the
  application after multipart parsing. Previews recheck the stored checksum.
- Files are retained when a database commit outcome is uncertain. Orphan
  recovery and duplicate handling remain open.
- The test client still emits an HTTPX deprecation warning.
- Node.js compatibility will be verified during frontend setup.
- Cloud infrastructure has not been provisioned.
- Performance targets have not been measured.
- The reconciliation workflow persists run-scoped normalized records, not
  authoritative business master tables. ERP/master-data integration is pending.
- Background jobs have durable status and recovery. Direct synchronous endpoints
  remain for compatibility; do not invoke both for the same paid operation.
  Provider calls may be repeated after an ambiguous failure. Per-attempt history
  and heartbeat lease renewal are deferred.
- Digital PDF extraction requires manual acceptance. OCR, authenticated review
  actors, malicious PDF isolation, and live-model quality measurements are pending.
- Successful AI usage is recorded; failed-call usage and pricing telemetry are pending.

## Verified Local Environment

- macOS 15.7.9
- Architecture: x86_64
- Python 3.13.17
- Node.js 26.15.0
- Docker 29.6.1
- Docker Compose 5.3.0

## Next Task

After local verification, Phase 2 is complete. Begin Phase 3 with
authentication, authorization and user-facing workflow integration.
