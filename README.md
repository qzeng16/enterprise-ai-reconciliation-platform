# LedgerWorks · Invoice reconciliation and human review

[Workflow guide](docs/user-guide.md) · [Architecture](docs/system-architecture.md) · [Evaluation results](docs/evaluation-results.md) · [Local setup](docs/container-and-ci.md)

LedgerWorks helps accounts payable teams investigate invoices before payment. It compares what was **ordered**, **received**, and **billed**, then shows the source records behind each exception. A reviewer can accept or reject a finding, leave a note, and save an audit report.

![In a synthetic AWS run, 13 invoice submissions produced 6 matches and 7 exceptions. Repeating the request reused the original job.](docs/ledgerworks-run.svg)

## Try the workflow

1. Follow the [local setup](docs/container-and-ci.md) and use the [user guide](docs/user-guide.md) to generate four synthetic CSV files.
2. Upload the purchase orders, goods receipts, invoices, and resubmissions. Select the four files and choose **Start reconciliation**.
3. Open **Findings**. Compare the expected and actual values, inspect the source evidence, and record a review decision.

**[Hosted demo](https://13.184.9.110/)** · Requires an approved account and may be offline to limit costs. Use synthetic data only. The [recorded cloud run](docs/evaluation-results.md) is available without signing in.

## Design decisions

- **Matching and AI.** Rules determine the reconciliation result. Optional LLM features extract fields from text PDFs and propose explanations with supporting evidence. The hosted demo disables live LLM calls.
- **Retries and recovery.** PostgreSQL tracks each job while Redis and Celery handle queueing and execution. A repeated request can reuse the existing job. A recovery drill tests what happens when a worker’s lease expires.
- **Review and audit.** Reviewers can challenge a finding without changing the underlying calculation. LedgerWorks does not authorize payments.

The evaluation uses synthetic cases. Live model quality, time savings, and customer production capacity have not been measured. OCR and live ERP integration are outside the current scope.

## Architecture

```mermaid
flowchart LR
    U[Browser / React] -->|HTTPS| C[Caddy gateway]
    C --> N[Nginx / web]
    N --> A[FastAPI + RBAC]
    A --> R[(Private RDS PostgreSQL)]
    A --> S[(Private S3)]
    A --> Q[(Redis broker)]
    D[Durable job dispatcher] --> R
    D --> Q
    Q --> W[Celery worker]
    W --> R
    W --> S
    W -. optional .-> L[LLM provider]
    G[GitHub Actions CI] -->|OIDC + SSM| H[EC2 deployment controller]
    H -. deploys .-> C
    H -. deploys .-> A
    H -. deploys .-> W
```

The gateway, web, API, Redis, dispatcher and worker run as Docker Compose
services on a single EC2 instance. S3 and RDS are managed AWS services.
See the [system design and trade-offs](docs/system-architecture.md).

## Stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Tailwind CSS, Vitest |
| API / backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Storage | PostgreSQL, AWS S3, local storage adapter |
| Async processing | Redis, Celery, durable PostgreSQL job state |
| AI | Optional OpenAI Responses API adapter, structured output and evidence validation |
| Security | Argon2id, JWT, RBAC, account approval, IAM, HTTPS |
| Deployment | Docker Compose, AWS EC2/RDS/S3/VPC, CloudFormation, SSM, GitHub Actions OIDC |
| Reliability | pytest, real queue smoke tests, structured logs, authenticated metrics, guarded deployment rollback |

## Quick start (local)

Prerequisites: Python 3.13, Docker with Compose, Git. Run from the repository
root. The isolated local stack uses its own generated credentials and data
volumes and exposes the web application on localhost only.

```bash
python3.13 scripts/init_stack.py
docker compose --env-file .env.stack -f compose.stack.yaml up -d --build --wait
docker compose --env-file .env.stack -f compose.stack.yaml exec api python -m scripts.create_admin
```

Open http://localhost:8080. Use the administrator you created.
See [local setup and CI](docs/container-and-ci.md) for details.

## Evaluation and reliability

See the [measured results](docs/evaluation-results.md) for:

- Exact anomaly-label accuracy, precision, recall and F1 from independently
  authored synthetic cases at increasing dataset sizes.
- Measured local parse-and-reconcile time and engine throughput.
- Full cloud upload, asynchronous job processing and duplicate-request checks.
- Client-observed public HTTPS latency, requests per second and error rate.

The reproducible measurement records are in [evaluation/](evaluation/).
These are synthetic test results, not results from real customers or a
production capacity guarantee. Live-model quality, billed LLM cost and manual
time savings are unmeasured.

The real queue recovery drill simulates an expired worker lease, recovers work
through Redis and Celery, validates the expected business outputs, and fences
the stale worker. A real GitHub Actions CI/CD run succeeded in 3m 33s.

## Tests and operations

```bash
cd backend
python -m ruff check app scripts tests
python -m pytest -q --tb=short
python -m scripts.smoke_queue --timeout 60 --recover-expired-lease
```

The backend tests and smoke require the local development PostgreSQL/Redis
services and the project virtual environment. The integrated CI workflow
provisions isolated services and validates the frontend and container stack.
A successful main-branch CI run publishes and deploys the Git commit to AWS.

## Documentation

- [System architecture and business requirements](docs/system-architecture.md)
- [User guide](docs/user-guide.md)
- [Reconciliation engine](docs/reconciliation.md) and [API](docs/reconciliation-api.md)
- [AI workflow](docs/ai-workflow.md) and [async jobs](docs/async-jobs.md)
- [Authentication and human review](docs/auth-and-review.md)
- [AWS infrastructure](docs/aws-infrastructure.md), [deployment](docs/aws-deployment.md) and [CI/CD](docs/aws-cd.md)
- [Operations and troubleshooting runbook](docs/reliability.md)
- [Evaluation results](docs/evaluation-results.md)
- [Demo and interview preparation](docs/demo-and-interview.md)
- [Current scope and limitations](docs/project-completion.md)

## Limitations

This is an independent, single-workspace portfolio project, not a deployed
enterprise customer product. The demo uses one EC2 instance and a Single-AZ
database. External alert routing, production disaster-recovery guarantees,
multi-tenancy, OCR, enterprise SSO and live provider quality evaluation remain
future work. All data used in the evaluation is synthetic.
