# Authentication and Human Review

## Workspace and permissions

This MVP models one company workspace. All approved users can read its
documents, reconciliation snapshots, AI evidence, processing jobs, reviews
and reports. It is not a multi-tenant application.

| Capability | ADMIN | ANALYST | REVIEWER | VIEWER |
| --- | --- | --- | --- | --- |
| Read business data | Yes | Yes | Yes | Yes |
| Upload, reconcile, submit/retry processing jobs, request AI | Yes | Yes | No | No |
| Approve extracted data and review anomalies | Yes | No | Yes | No |
| Generate a report | Yes | Yes | Yes | No |
| Approve accounts, change roles, read audit events | Yes | No | No | No |

Registration always creates an inactive VIEWER. An administrator verifies
the person's identity outside the application before activating an account.
No user can grant themselves access or choose a role during signup.

## Local setup

From the backend directory in the existing virtual environment:

```bash
python -m pip install -r requirements-auth.txt
python -m scripts.prepare_auth_secret
python -m scripts.prepare_auth_migration
python -m alembic upgrade head
python -m scripts.create_admin
```

The bootstrap script requests an email and a hidden password (15-128
characters). It never changes an existing administrator. The signing key is
generated in the ignored root .env.auth file with mode 0600. Do not commit
the key, expose it to the browser or send it to another person.

Start FastAPI and visit /docs. Call POST /api/v1/auth/login using the
administrator's email and password. Use the returned access_token with
the Swagger Authorize button (Bearer authentication). Business endpoints
return 401 without a valid token and 403 for insufficient permissions.
Restart the API and workers after changing configuration.

## API additions

Paths are relative to /api/v1.

| Method and path | Purpose |
| --- | --- |
| POST /auth/register | Request an account (202) |
| POST /auth/login | Obtain a short-lived access token |
| GET /auth/me | Current user |
| POST /auth/logout | Revoke all of the current user's tokens |
| POST /auth/change-password | Change password and revoke tokens |
| GET /users | Admin-only paginated account list |
| PATCH /users/{user_id} | Admin changes role and active state |
| POST /anomalies/{anomaly_id}/review | Record ACCEPT or REJECT, note and optional explanation ID |
| GET /anomalies/{anomaly_id}/review | Retrieve an existing decision |
| GET /reconciliations/{run_id}/reviews | List recorded decisions |
| GET /reconciliations/{run_id}/review-summary | Live aggregate review counts |
| POST /reconciliations/{run_id}/reports | Persist a deterministic summary snapshot |
| GET /reconciliations/{run_id}/reports | List report snapshots |
| GET /reports/{report_id} | Read a saved report |
| GET /audit-events | Admin-only paginated audit trail |

Passwords are hashed with Argon2id. JWTs are HS256-signed with a fixed
issuer and audience; the database is consulted for the current role,
active state and token version on protected requests. Tokens expire in
30 minutes by default. Changing account access, changing passwords or
logging out increments token_version and invalidates outstanding tokens.
Five failed login attempts lock an active account for 15 minutes.
Workers recheck the current requesting user's role and status when claiming
a job; historical and trusted internal jobs may have no requesting user.

## Review and reporting semantics

A reviewer may link the decision to an existing AI explanation for the
same anomaly. Decisions never change the deterministic reconciliation
result or authorize payment. The first decision is immutable; identical
retries are idempotent and conflicting requests return 409.

Reports preserve run totals, counts by anomaly code and current reviewer
decision counts at generation time. These are deterministic summaries,
not LLM-written recommendations. Evidence-backed AI hypotheses remain in
the existing explanation API. Historical reports do not change when new
reviews arrive.

Application audit events record authenticated operations and resource IDs
without raw document content, passwords or signing keys. Business mutations
and their audit events commit together. Old records may have no actor.
This is an application audit trail, not a tamper-proof external ledger.

## Deployment boundaries

Local MVP only. HTTPS, production secrets, request limits, IP-level rate
limits, monitoring, secure browser token handling and a security review
are required before public deployment. Email verification, account
recovery, MFA, enterprise SSO, refresh tokens and multi-tenant isolation
are deferred. Per-account lockout alone does not prevent distributed abuse.

## Tests

The test suite uses signed test tokens and real database users, not an
authorization bypass. It covers public/protected routes, role boundaries,
approval, login errors, lockout, token expiry/revocation, password changes,
human decisions, immutable reports and audit records, plus worker access
rechecks. It does not require a paid LLM provider.
