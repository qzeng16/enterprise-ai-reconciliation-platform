# Project Status

## Current Phase

Phase 1 - Backend and database.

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
- Local baseline after reconnecting PostgreSQL: 11 tests passed, 1 warning.

## Current Task

Step 1.4 - Verify CSV upload, local storage and preview on the development Mac.
The upload stores metadata in `documents`. A `PARSED` file passed CSV structure
checks. Business fields and ledger entries have not been validated or imported.

- [ ] Run all backend tests with the PostgreSQL container healthy.
- [ ] POST `data/synthetic/sample_purchase_orders.csv` as `PURCHASE_ORDER`
      to `/api/v1/documents`. Check for HTTP 201, PARSED and 3 data rows.
- [ ] GET `/api/v1/documents/{id}/preview?limit=1` using the returned ID.
      Check for one visible row, SKU LAP-001 and a total row count of 3.

## Development Roadmap

- [x] Phase 0: Planning and initialization
- [ ] Phase 1: Backend and database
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

## Verified Local Environment

- macOS 15.7.9
- Architecture: x86_64
- Python 3.13.17
- Node.js 26.15.0
- Docker 29.6.1
- Docker Compose 5.3.0

## Next Task

After local verification, create reproducible synthetic three-way matching cases.
