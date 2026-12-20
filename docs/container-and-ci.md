# Containerization, CI and Cloud Storage

## Scope

This step creates a production-style but **local-only** Docker Compose stack
and GitHub Actions CI. No AWS resources are provisioned, and no LLM provider
is called by the test stack. The actual AWS deployment and its cost/security
review are separate.

## Architecture

```mermaid
flowchart LR
  Browser -->|127.0.0.1:8080| Nginx["Nginx + React build"]
  Nginx -->|/api and /health| API["FastAPI"]
  API --> DB[(PostgreSQL)]
  API --> Redis[(Redis)]
  API --> Storage[(Object storage)]
  Redis --> Worker["Celery worker"]
  Worker --> DB
  Worker --> Storage
  Dispatcher --> Redis
  Dispatcher --> DB
  Migrate["One-shot Alembic migration"] --> DB
```

The backend image is shared by the API, worker, migration and dispatcher.
PostgreSQL and Redis must be healthy; the one-shot migration must finish
successfully before application services start. Nginx serves compiled static
assets and proxies the API and health endpoints, keeping browser requests on
one origin. The backend image runs as a non-root application user.

The local stack binds only the Nginx port to loopback. PostgreSQL, Redis and
the raw API are not published to the host. The Compose bridge is a local
trust boundary, not a substitute for a production VPC or security groups.

## Start the isolated stack

Requires Docker Desktop and the repository's Python environment. Run from
the repository root:

```bash
python scripts/init_stack.py
docker compose --env-file .env.stack -f compose.stack.yaml config -q
docker compose --env-file .env.stack -f compose.stack.yaml up -d --build --wait --wait-timeout 180
bash scripts/verify_stack.sh
docker compose --env-file .env.stack -f compose.stack.yaml exec api python -m scripts.create_admin
```

Visit http://127.0.0.1:8080. The bootstrap is needed once because the container
database is independent of the development database at port 5432. Existing
development documents and runs are not imported or overwritten. Do not use
the local administrator's credentials in a future production environment.

The initializer creates an ignored .env.stack with randomly generated
database credentials and signing key (mode 0600); it never prints secrets or
overwrites an existing file. Keep it together with backups of the local
database; deleting it and generating different credentials won't reset an
existing database password. It is intentionally not copied into any image.
Docker administrators can inspect container environment variables; production
secrets need restricted host access and an appropriate secrets mechanism.

Only local storage is configured in compose.stack.yaml. LLM access is disabled.
A different local host port can be selected by updating STACK_WEB_PORT in
.env.stack. The original compose and development script remain available.

## Operate and verify

```bash
docker compose --env-file .env.stack -f compose.stack.yaml ps -a
docker compose --env-file .env.stack -f compose.stack.yaml logs --tail=100 api worker dispatcher
bash scripts/verify_stack.sh
docker compose --env-file .env.stack -f compose.stack.yaml down
```

The smoke checks the compiled UI, proxy readiness, unauthorized API behavior,
migration revision, deployed worker response and real queue workflow against
independent synthetic data. It does not require an administrator or AWS key,
and the queue smoke removes only its own synthetic records. The build and
runtime are deliberately separated: Nginx never uses the Vite dev server.

Normal `down` preserves PostgreSQL, Redis and document volumes. Do not add
`-v` unless you explicitly intend to erase this isolated stack. Use the
original development workspace for Run #69 and existing data. If startup
fails, inspect the migration service first, then API or worker logs.

## S3 object storage adapter

The API, worker and reconciliation logic use a common ObjectStorage contract.
LocalStorage is still the default. S3Storage is selected using the following
environment variables (deployment example, not real resource identifiers):

```dotenv
STORAGE_BACKEND=s3
S3_BUCKET=your-private-bucket
S3_PREFIX=documents
S3_REGION=us-east-1
```

All application processes must use the same storage configuration. The
database stores opaque object names, not bucket URLs or credentials. The
adapter uses conditional creation, server-side AES256 encryption, bounded
reads and closed streaming bodies. The existing services still verify file
checksums before using the contents. SDK exceptions are translated to
sanitized storage failures. No AWS credentials are embedded in code.

For AWS deployment, use a private general-purpose S3 bucket with all public
access blocked and an EC2 IAM instance role. The application requires only
object-level GetObject, PutObject and DeleteObject scoped to the prefix.
For example, attach a policy with the following statement after replacing
the placeholder bucket:

```json
{
  "Effect": "Allow",
  "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
  "Resource": "arn:aws:s3:::YOUR_BUCKET/documents/*"
}
```

No static access key or list-bucket permission is necessary for normal
operations. Production provisioning, versioning/retention, backup policies,
TLS and IAM verification are deferred until cost approval. Switching an
existing populated database from local storage to S3 requires separately
copying its files under the exact object keys and verifying checksums. Begin
cloud demos with a fresh database and synthetic inputs rather than assuming
automatic migration. Tests use the SDK Stubber (no live S3 network calls).

## GitHub Actions

The workflow `.github/workflows/ci.yaml` runs on pushes to main, pull
requests and manual dispatches. It has three jobs:

- Backend validation: PostgreSQL and Redis service containers, base and
  feature dependencies, Ruff, Alembic migrations, pytest, real queue smoke.
- Frontend validation: locked npm dependencies, Vitest, production build
  and runtime dependency audit.
- Container build and integration smoke: build both images, start the
  isolated stack, run health/proxy/queue checks and clean CI-only volumes.

The CI database password is an isolated test value, not a production secret.
No cloud deployment happens on push. Deployment credentials, versioned
images, AWS HTTPS routing, deployment verification and rollback approval
will be added in the next step.

For local rollback, retain the last known-good Git revision, build from that
revision after reviewing compatibility with the current database schema, and
restore the previous image/configuration. Do not automatically downgrade a
database with real records. Back up the database and verify migration
compatibility before a production release; a schema rollback may require
an explicit recovery plan.

References:
- [Docker Compose startup dependencies](https://docs.docker.com/compose/how-tos/startup-order/)
- [GitHub Actions service containers](https://docs.github.com/en/actions/tutorials/use-containerized-services/use-docker-service-containers)
- [Boto3 S3 get_object](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/get_object.html)
