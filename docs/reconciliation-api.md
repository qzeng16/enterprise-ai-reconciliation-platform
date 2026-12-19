# Reconciliation API and Persistence

## Quick start

From the backend directory, with the existing PostgreSQL container running:

```bash
python -m scripts.prepare_reconciliation_migration
python -m ruff check --select I --fix app/models/__init__.py
python -m alembic upgrade head
python -m alembic current
python -m pytest -q --tb=short
```

Revision `9e78d51c403a` adds four tables without changing the eight existing
business tables. The preparation helper locates the configured Alembic
versions folder and registers the new ORM module while preserving existing
model exports. Once committed, the normal upgrade command suffices.

## Workflow and endpoints

1. Upload the generated purchase-order, goods-receipt, invoice and resubmission
   CSVs via `POST /api/v1/documents`. Record their returned document IDs.
2. Submit the IDs in that order to `POST /api/v1/reconciliations`.

Example body (replace IDs with the uploaded IDs):

```json
{"document_ids": [1, 2, 3, 4]}
```

At least one invoice document is required. Purchase orders and receipts may
be omitted to detect missing matches. Up to 20 distinct documents, 40 MiB of
original bytes and 20,000 normalized records are supported per synchronous run.
These are initial resource limits, not measured production capacity.

| Method | Path (relative to /api/v1/reconciliations) | Purpose |
|---|---|---|
| POST | / | Create a completed run (201) or reuse an identical run (200) |
| GET | / | List runs |
| GET | /{run_id} | Summary and ordered source metadata |
| GET | /{run_id}/results | List invoice results; filter by matched=true/false |
| GET | /{run_id}/anomalies | List anomalies; filter by code or invoice_result_id |
| GET | /{run_id}/sources/{document_id}/records | Paginated normalized evidence |

List endpoints support offset (default 0) and limit (default 20, maximum 100).
Invalid documents and ambiguous master identities return 422; unknown documents
or runs return 404. A storage or database failure during creation returns 500
without exposing internal error details. OpenAPI documentation is available at
`/docs` in the local development app.

An anomaly has a stable ID, invoice-result ID, deterministic code, field,
message, expected and actual values, difference and evidence references.
Numeric comparisons are represented as decimal strings, not JSON floats.
Evidence refers to a run source document ID and its one-based data-record
number. Use offset=record_number-1 and limit=1 to retrieve the corresponding
normalized record.

## Data model and transaction boundary

- reconciliation_runs: fingerprint, algorithm version, invoice/match/anomaly
  counts, creation time.
- reconciliation_sources: source identity, ordered position, checksum, file
  metadata and a typed JSONB snapshot of all normalized rows.
- reconciliation_invoices: one row per invoice submission in a run, including
  duplicate submissions. Composite foreign keys constrain results to sources
  in the same run.
- reconciliation_anomalies: one row per issue, linked to the invoice result.
  Evidence is stored as bounded JSONB references.

All four tables are written in one database transaction. Failures roll back
the entire run but retain separately uploaded documents. Stable unique keys
and query indexes support pagination and anomaly review.

The normalized snapshot is intentionally run-scoped. The three document types
have different schemas and valid conflicting evidence must not overwrite an
earlier run or disappear under a global invoice uniqueness constraint. The
original supplier/order/receipt/invoice tables are reserved for authoritative
business-entity integration; this MVP does not populate them. JSONB snapshot
records preserve decimal strings and dates exactly and retain original record
numbers. The relational results and anomalies support operational queries.
The entire bounded source JSONB is read before slicing records for the API;
large-scale row-level indexing is deferred.

## Replay safety and limitations

The fingerprint hashes the ordered document IDs, recorded checksums, document
types and algorithm version. The unique PostgreSQL constraint is the
concurrency guard. The same ordered input returns the existing completed
run, including after a lost response. A different order may produce a new run,
since the first submitted invoice wins duplicate resolution. Change
ENGINE_VERSION when matching semantics change. New runs verify file integrity;
replays return the stored snapshot without re-reading source bytes.

There is no external ERP integration, authentication, queue or failed-run
history yet. Development endpoints must not be exposed publicly. Future work
will add asynchronous jobs, authorization, human review and AI explanations.

Downgrading to `155a78e36ecf` drops only the new reconciliation tables and their
stored results. Back up first if the results must be kept. No downgrade is
required for normal development.
