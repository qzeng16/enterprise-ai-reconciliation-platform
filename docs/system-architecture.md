# System Architecture and Design Decisions

## Business problem

Accounts-payable and operations teams compare purchase orders (ordered),
goods receipts (received), and invoices (billed). Manual comparison does not
scale well across multiple files and may miss duplicate submissions, missing
references, quantity differences and price/amount mismatches. LedgerWorks
supports review before payment decisions; it does not authorize or execute payments.

## Target users and requirements

| User | Responsibilities |
|---|---|
| Administrator | Approve accounts, assign roles, monitor, and audit |
| Analyst | Upload inputs, validate records and submit reconciliation jobs |
| Reviewer | Inspect evidence, accept/reject findings and record notes |
| Viewer | Read permitted documents, runs and reports |

Functional requirements are authenticated file upload and preview, normalized
validation, deterministic three-way matching, anomaly identification, durable
async processing, optional structured PDF extraction, evidence-grounded AI
hypotheses, human review, reports and audit history.

Non-functional priorities are correctness, reproducible evidence, input and
access controls, bounded resource consumption, operational visibility, retry
safety and a low-cost repeatable deployment. Demo thresholds in the operations
runbook are proposed targets rather than production SLAs.

## Logical and deployment architecture

```mermaid
flowchart TB
    U[Approved workspace user]
    subgraph AWS[AWS demo stack]
       subgraph EC2[EC2 / Docker Compose]
          C[Caddy TLS gateway]
          N[Nginx / React]
          A[FastAPI API]
          Q[(Redis)]
          D[Job dispatcher]
          W[Celery worker]
          C --> N --> A
          A --> Q --> W
          D --> Q
       end
       R[(RDS PostgreSQL / private subnet)]
       S[(S3 / private bucket)]
       A -->|TLS| R
       D -->|TLS| R
       W -->|TLS| R
       A -->|IAM| S
       W -->|IAM| S
    end
    U -->|HTTPS| C
    Git[GitHub Actions] -->|OIDC / constrained SSM deployment| EC2
    W -. optional structured requests .-> L[LLM API]
```

EC2 has public HTTPS, no inbound SSH, and a restricted instance role.
PostgreSQL is private and uses TLS; application and administration roles are
separate. S3 public access is blocked. AWS Systems Manager provides operator
access and deployment commands without public SSH or long-lived GitHub keys.

## Data model

```mermaid
erDiagram
    USERS ||--o{ PROCESSING_JOBS : requests
    USERS ||--o{ AUDIT_EVENTS : acts
    DOCUMENTS ||--o| DOCUMENT_EXTRACTIONS : extracted_into
    RECONCILIATION_RUNS ||--o{ RECONCILIATION_SOURCES : uses
    DOCUMENTS ||--o{ RECONCILIATION_SOURCES : referenced
    RECONCILIATION_RUNS ||--o{ RECONCILIATION_INVOICES : contains
    RECONCILIATION_INVOICES ||--o{ RECONCILIATION_ANOMALIES : flags
    RECONCILIATION_ANOMALIES ||--o| ANOMALY_EXPLANATIONS : explained
    RECONCILIATION_ANOMALIES ||--o| ANOMALY_REVIEWS : reviewed
    RECONCILIATION_RUNS ||--o{ BUSINESS_REPORTS : snapshots
```

Original document bytes are immutable objects referenced by metadata and
checksum. Reconciliation outputs are run-scoped snapshots with original source
references. Existing purchase-order, goods-receipt and invoice master tables
are schema foundations, not an integrated ERP source of truth.

Processing jobs preserve durable state, attempts, availability, lease tokens and
results in PostgreSQL. Redis carries job references; a dispatcher republishes
due or expired work. Atomic claims, lease fencing and stable input fingerprints
avoid concurrent duplicate execution and stale result writes. The design assumes
at-least-once message delivery, not exactly-once delivery.

## ADR summary

| Decision | Rationale | Trade-off |
|---|---|---|
| Modular monolith plus worker | Shared domain logic; simple deploy and debugging | API and worker release together |
| PostgreSQL + S3 | Durable relational facts/audits and original file storage | Cross-system consistency needs recovery strategy |
| Redis + Celery | Lightweight asynchronous execution | Broker message delivery is not itself durable business state |
| Decimal and typed rules | Deterministic reproducible financial decisions | Rules need domain-specific configuration and validation |
| Optional structured LLM | Understand PDF and suggest evidence-linked hypotheses | Provider latency/cost; untrusted model output |
| No mandatory RAG | Direct records/evidence are sufficient for this workflow | Retrieval becomes relevant if policy/document corpus expands |
| JWT + RBAC + approvals | Explicit action permissions for a small workspace | No SSO or tenant isolation |
| Single EC2 Compose + RDS/S3 | Cost-conscious cloud delivery and practical troubleshooting | Single-instance availability; brief release interruptions |
| CloudFormation + OIDC + SSM | Reproducible infra, short-lived release credentials, no public SSH | Trusted main code can control the application host |
| Guarded rollback | Restore previous image only if schema still compatible | Database rollback requires a separate backup/restore procedure |
| Local JSON logs + protected metrics | Low overhead and no new paid custom metrics | Per-process metrics, no central retained time series or pager |

## Security and reliability review

Implemented controls include password hashing, lockout, role enforcement,
approval-required registration, JWT validation and revocation, file size and type
checks, strict normalized data validation, source checksums, manual AI acceptance,
audit records, TLS, private storage/database, and restricted IAM.
Public-facing file upload is still a risk: malware scanning, isolated PDF
parsing, independent penetration testing, tenant isolation and rate limiting
beyond existing authentication protections require further work before real
customer onboarding. Only synthetic/public permitted files should be uploaded.
