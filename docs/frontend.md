# Web Workspace

A React/TypeScript interface over the existing REST API. The frontend displays
backend results and never implements its own financial matching or AI reasoning.

## Local development

Prerequisites: the project virtual environment, backend dependencies through
Step 3.1, Node.js 22.12 or newer, Docker Desktop, PostgreSQL migrations at head,
and a local administrator account. The dependency lock includes macOS Intel
native packages as well as the Linux build environment packages.

From the repository root:

```bash
(cd frontend && npm ci && npm test && npm run build)
(cd backend && ../.venv/bin/python -m scripts.generate_synthetic_data)
bash scripts/dev.sh
```

Visit http://127.0.0.1:5173 and sign in with the local administrator account.
The script starts PostgreSQL and Redis through Compose, and supervises the
FastAPI server, Celery worker, dispatcher and Vite development server. It
expects ports 8000 and 5173 to be free. Ctrl+C stops only the processes it
started; the Docker data services remain up.

The Vite proxy forwards /api and /health to the local FastAPI server. There is
no cross-origin browser token transfer, and no permissive CORS rule is added.
The application uses hash routing, so direct links work on a static host
without extra route rewrite rules. The production build is in frontend/dist;
the development server is not a production deployment.

## Workflow

1. Sign in, or request a new account and have an administrator activate it.
2. Upload the generated purchase_orders.csv, goods_receipts.csv, invoices.csv
   and resubmissions.csv from data/synthetic/three_way with the correct
   document types. Upload requests store files and metadata.
3. Preview any document and inspect its validation results. Select those
   four files in Documents and start a reconciliation.
   Incorrect or obsolete uploads can be deleted from the library by an
   administrator or analyst. See [document deletion](document-deletion.md)
   for evidence retention and active-job restrictions.
4. Processing Jobs polls the durable job status. A successful job opens
   its reconciliation result. Inspect the invoice results, source snapshots
   and anomaly evidence.
5. On the Findings tab, open a finding, enter a review note and record
   a final decision with the appropriate role.
6. In Reports, generate and open an immutable report snapshot. An admin can
   inspect the audit trail and manage user accounts.

The optional PDF extraction and anomaly explanation buttons submit queue jobs
only after explicit confirmation. They require AI configuration and may incur
provider charges. A PDF extraction must receive reviewer acceptance before
the backend can use it in a reconciliation. Uploads themselves do not call an
LLM. The synthetic CSV demo does not need an LLM key.

## Design decisions

- Browser access tokens live in memory and are removed on reload, expiry,
  sign-out or an authenticated 401. No refresh token or persistent browser
  token is issued. The server remains authoritative for RBAC and revocation.
- Role-aware navigation helps users find available operations. The frontend is
  not a security boundary: API guards enforce every protected operation.
- Job and summary polling use one request at a time, abort pending work when
  a screen unmounts, and surface API failures rather than inventing status.
- Tables use bounded pages; dashboard metrics describe the latest completed
  run only, not workspace-wide aggregates. Job history is paginated.
- AI explanations and review decisions do not modify deterministic findings.
- The UI is written in English for portfolio demonstrations and a US
  enterprise audience. The LedgerWorks label is a product name for the
  existing project, not a separate application or customer deployment.

## Frontend tests

```bash
cd frontend
npm ci
npm test
npm run build
```

Vitest tests cover the JSON and multipart API boundaries, auth errors,
role-dependent controls, login, registration and sign-out. Production type
checking is part of the build.

The live workflow passed once in the independent development environment
using Chromium, FastAPI, Redis, Celery and PostgreSQL.

The Playwright live workflow is intended ONLY for an isolated local test
database and workspace. It creates synthetic documents, jobs, audit events
and immutable review/report records that are not deleted automatically.
The test is skipped without explicit permission to write. Start the full
local stack against a disposable test database, generate the synthetic data,
install the Chromium test browser with `npx playwright install chromium`,
and configure E2E_EMAIL and E2E_PASSWORD through the shell's secure
environment (do not commit them, pass passwords as CLI arguments, or paste
them into chat). Set E2E_ALLOW_WRITES=1 and run `npm run test:e2e`.
The test checks synthetic fixture totals (13 submissions, 6 matched and 7
exceptions), review, report and audit behavior without any paid AI calls.
On an already provisioned Chromium installation, E2E_CHROMIUM_PATH can point
to the browser binary.

## Limitations

This is a local MVP, not a public cloud deployment. No OCR, multi-tenant
isolation, password recovery, SSO, refresh tokens, chart export, permanent
file purge or document restoration UI. Public deployment still requires HTTPS, production secret
management, request limits, monitoring and further security checks.
