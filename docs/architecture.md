# System Architecture

## Architecture Style

Modular monolith with asynchronous background workers.

## Application Components

- React and TypeScript frontend.
- FastAPI REST API.
- PostgreSQL relational database.
- SQLAlchemy ORM and Alembic migrations.
- Redis message broker.
- Celery background workers.
- Local storage and AWS S3 integration.
- External LLM API.

## Processing Workflow

1. Authenticate and authorize the user.
2. Validate and store uploaded documents.
3. Create a persistent processing task.
4. Parse and extract document information.
5. Normalize and validate business records.
6. Execute deterministic reconciliation.
7. Detect and persist anomalies.
8. Generate evidence-based AI explanations.
9. Support human review and reporting.
10. Record audit events and operational metrics.

## Architecture Decisions

- Keep business logic independent of API endpoints.
- Share application services between API and workers.
- Use Decimal and NUMERIC for financial calculations.
- Treat PostgreSQL as the business source of truth.
- Separate AI-generated content from business facts.
- Preserve historical reconciliation results.
- Design background tasks for idempotent execution.
- Require human approval for financial decisions.

## Planned Deployment

- AWS EC2 for application services.
- AWS RDS for PostgreSQL.
- AWS S3 for document storage.
- Nginx for reverse proxy and HTTPS.
- GitHub Actions for CI/CD.
- CloudWatch for logging and monitoring.

The initial deployment intentionally accepts
single-instance infrastructure limitations.
