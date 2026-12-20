# Demo, Resume and Interview Guide

## English demo video (approximately 3–4 minutes)

Record the actual deployed workspace and GitHub Actions run. Use the generated
synthetic run, leave its findings pending until the recording, and do not show
passwords, tokens, secret values, account billing details or private business data.

| Time | Screen / narration |
|---|---|
| 0:00–0:25 | Dashboard: “LedgerWorks is a finance operations platform for matching purchase orders, goods receipts, and invoices. I built it to move beyond an AI prototype into a complete, deployed business workflow.” |
| 0:25–0:55 | Architecture: “The API, frontend and workers run on an EC2 Docker Compose deployment. PostgreSQL stores durable business and job state. S3 preserves source files, and Redis and Celery handle background work.” |
| 0:55–1:30 | Documents / jobs: “I upload four synthetic input files and submit an asynchronous reconciliation. The worker validates the inputs, reconciles ordered, received and billed quantities, and persists the results.” |
| 1:30–2:15 | Run detail / evidence: “The synthetic fixture covers 13 submissions with six expected matches and seven expected exceptions. The core decisions come from tested deterministic rules, not an LLM. An optional AI layer extracts structured information and suggests evidence-linked hypotheses; a person remains responsible for approval.” |
| 2:15–2:45 | Review and report: “A reviewer can inspect the source data, accept or reject a finding, record a note, and generate a preserved report. The system maintains audit history.” |
| 2:45–3:25 | Actions and monitoring: “The CI pipeline tests the backend, frontend and container stack before publishing a main-branch release through OIDC and SSM. The successful recorded pipeline took three minutes and thirty-three seconds. The system also measures API latency and includes a recovery drill for an expired worker lease.” |
| 3:25–3:45 | Evaluation: “Here are my measured synthetic evaluation and API benchmark results. These measure a bounded demo workload, not production capacity. I deliberately chose a low-cost single-instance architecture and kept paid AI calls optional.” |

Use QuickTime Player or macOS screen recording to make the actual English video.
Show only measured values from `docs/evaluation-results.md`; narrate any caveat.
If live AI is disabled, show the implemented design/test evidence rather than
pretending an explanation was generated live.

## Resume-ready project description

**Enterprise AI Document & Reconciliation Platform (LedgerWorks)**
*Python, FastAPI, React, TypeScript, PostgreSQL, Celery, Redis, Docker, AWS*

- Designed and deployed an end-to-end finance operations platform supporting document ingestion, deterministic three-way reconciliation, evidence-linked exception review, reporting, and role-based access control.
- Implemented a durable asynchronous processing workflow with PostgreSQL-backed job state, Redis/Celery workers, idempotent submission, retries, lease fencing, and optional structured LLM extraction and evidence validation.
- Automated containerized AWS deployment through GitHub Actions, OIDC, and SSM with integrated tests, HTTPS verification, guarded rollback, structured logs, and operational metrics.

Add measured scale and latency only after reading the generated evidence.
An exact synthetic anomaly-label result must be identified as synthetic; do not
claim real-customer impact, live-model accuracy or a time saving without data.

## Technical and FDE interview preparation

**What business problem did you solve?**
Three-way invoice matching identifies discrepancies before payment review.
The workflow reduces fragmented manual checks by collecting normalized records,
rule outputs, source evidence, and human decisions in a single workspace.

**Why not let an LLM perform reconciliation?**
Financial calculations and matching must be deterministic, auditable and tested.
The LLM is optional for unstructured extraction and hypotheses; schema and
evidence validation plus human approval protect the core workflow.

**Why PostgreSQL job state as well as Redis?**
Redis transports work; PostgreSQL stores authoritative state, availability,
attempt counts and leases. If publication is lost, the dispatcher can retry.
A later worker may safely recover an expired lease, and the stale holder is fenced.

**How do duplicate requests behave?**
A canonical input fingerprint identifies an existing durable job. Atomic claims
and idempotent business snapshots protect against duplicated deliveries. This
provides controlled at-least-once processing, not a claim of exactly-once delivery.

**How did you secure deployment?**
The database and S3 bucket are private, HTTPS terminates at the gateway, and
the instance role has restricted access. CI assumes a temporary OIDC role tied
to the specific repository and main branch. SSM controls releases without
public SSH or long-lived CI AWS keys.

**Describe a production troubleshooting example.**
The first AWS deployment hit a Docker Buildx minimum-version constraint.
A second issue involved TLS for a public IP without a client SNI field. The fix
configured the gateway's default SNI. The initial GitHub deployment also failed
because the GitHub-issued immutable OIDC subject included owner and repository
IDs, while the IAM trust policy used the older format. Each was resolved using
actual error logs and verified by a successful deployment or readiness check.

**What happens if deployment fails?**
The host retains the previous successful image set. A rollback checks the live
Alembic revision before stopping services. Schema incompatibility is a deliberate
refusal; it needs a separate migration or data restoration decision.

**How did you measure quality and reliability?**
Use independently authored labels at multiple synthetic scales, actual public
HTTPS read-load results, the real asynchronous synthetic workflow, and the
accelerated lease-expiry recovery drill. Explain measured request latency versus
server latency and why a small load test is not a production SLA.

**How would you onboard a real customer?**
Discover schema variations, supplier identifiers, units/currencies, matching
tolerances, review workflow, integration constraints, privacy requirements and
acceptance criteria. Agree on a representative authorized golden dataset.
Deploy a limited pilot with human oversight; add monitoring, security hardening
and measurable business acceptance before broad use.

**What would you change at larger scale?**
Use measured bottlenecks to justify multi-instance API/worker deployment,
centralized telemetry, backlog-driven workers, managed broker availability,
database indexing and tested recovery. Introduce tenant isolation, SSO and
ERP integration only after the customer requirements are defined.
