from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from auth_support import TEST_CONFIG, TEST_PASSWORD, seed_user
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.documents import get_storage
from app.api.v1.jobs import get_publisher
from app.core.auth_config import get_auth_settings
from app.core.security import AUDIENCE, ISSUER, create_access_token, signing_key
from app.db.session import engine, get_db
from app.integrations.llm.provider import DisabledProvider
from app.integrations.storage.local import LocalStorage
from app.main import app
from app.models.auth import User
from app.models.reconciliation import ReconciliationAnomaly
from app.schemas.auth import Role
from app.tasks.worker import execute_job
from scripts.generate_synthetic_data import generate

API = "/api/v1"


@pytest.fixture
def context(tmp_path, monkeypatch):
    storage = LocalStorage(tmp_path / "storage")
    with engine.connect() as connection:
        transaction = connection.begin()

        def sessions():
            return Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,
            )

        def override_db():
            with sessions() as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
        monkeypatch.setitem(app.dependency_overrides, get_storage, lambda: storage)
        monkeypatch.setitem(
            app.dependency_overrides, get_publisher, lambda: lambda _: None
        )
        monkeypatch.setitem(
            app.dependency_overrides, get_auth_settings, lambda: TEST_CONFIG
        )
        with sessions() as db:
            admin = seed_user(db, Role.ADMIN)
            analyst = seed_user(db, Role.ANALYST)
            reviewer = seed_user(db, Role.REVIEWER)
            viewer = seed_user(db, Role.VIEWER)
        try:
            with TestClient(app) as client:
                yield client, sessions, storage, admin, analyst, reviewer, viewer
        finally:
            transaction.rollback()


def headers(user):
    return {"Authorization": f"Bearer {create_access_token(user, TEST_CONFIG)}"}


def login(client, email, password=TEST_PASSWORD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


@pytest.mark.parametrize(
    "path",
    [
        "/documents",
        "/reconciliations",
        "/jobs",
        "/documents/1/preview",
        "/documents/1/pdf-text",
        "/documents/1/extraction",
        "/anomalies/1/explanation",
        "/anomalies/1/review",
        "/reconciliations/1/review-summary",
        "/reports/1",
        "/audit-events",
        "/users",
    ],
)
def test_every_business_read_requires_authentication(context, path):
    client, *_ = context
    response = client.get(API + path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "path,body",
    [
        ("/jobs", {"kind": "EXTRACT", "document_id": 1}),
        ("/reconciliations", {"document_ids": [1]}),
        ("/documents/1/extraction", {}),
        ("/documents/1/extraction/review", {"decision": "ACCEPT"}),
        ("/anomalies/1/explanation", {}),
        ("/anomalies/1/review", {"decision": "ACCEPT", "note": "Review"}),
        ("/reconciliations/1/reports", {}),
    ],
)
def test_every_business_write_requires_authentication(context, path, body):
    client, *_ = context
    assert client.post(API + path, json=body).status_code == 401


def test_login_and_token(context):
    client, _, _, admin, *_ = context
    response = login(client, admin.email)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["role"] == "ADMIN"
    assert body["expires_in"] == 1800
    assert response.headers["cache-control"] == "no-store"
    assert "password" not in body["user"] and "password_hash" not in body["user"]
    me = client.get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["id"] == admin.id


@pytest.mark.parametrize(
    "mode", ["expired", "wrong-audience", "wrong-issuer", "wrong-key", "none"]
)
def test_invalid_jwt_claims(context, mode):
    client, _, _, admin, *_ = context
    now = datetime.now(UTC)
    claims = {
        "sub": str(admin.id),
        "ver": admin.token_version,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=10),
        "jti": str(uuid4()),
    }
    key, algorithm = signing_key(TEST_CONFIG), "HS256"
    if mode == "expired":
        claims["exp"] = now - timedelta(seconds=1)
    elif mode == "wrong-audience":
        claims["aud"] = "other"
    elif mode == "wrong-issuer":
        claims["iss"] = "other"
    elif mode == "wrong-key":
        key = "unrelated-secret-" + "y" * 40
    else:
        key, algorithm = "", "none"
    token = jwt.encode(claims, key, algorithm=algorithm)
    assert (
        client.get(
            f"{API}/documents", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 401
    )


def test_registration_requires_approval(context):
    client, sessions, _, admin, *_ = context
    email = f"pending-{uuid4().hex}@example.com"
    body = {"email": email, "password": TEST_PASSWORD}
    first = client.post(f"{API}/auth/register", json=body)
    duplicate = client.post(f"{API}/auth/register", json=body)
    assert first.status_code == duplicate.status_code == 202
    assert first.json() == duplicate.json()
    assert login(client, email).status_code == 401
    with sessions() as db:
        pending = db.scalar(select(User).where(User.email == email))
        assert pending.role == "VIEWER" and not pending.is_active
        assert pending.password_hash.startswith("$argon2id$")
        assert pending.password_hash != TEST_PASSWORD
        pending_id = pending.id
    approved = client.patch(
        f"{API}/users/{pending_id}",
        headers=headers(admin),
        json={"role": "ANALYST", "is_active": True},
    )
    assert approved.status_code == 200, approved.text
    assert login(client, email).status_code == 200


def test_password_validation_does_not_echo_secret(context):
    client, *_ = context
    value = "secret-too"
    r = client.post(
        f"{API}/auth/register", json={"email": "a@example.com", "password": value}
    )
    assert r.status_code == 422
    assert value not in r.text


def test_cannot_self_register_as_admin(context):
    client, *_ = context
    r = client.post(
        f"{API}/auth/register",
        json={"email": "a@example.com", "password": TEST_PASSWORD, "role": "ADMIN"},
    )
    assert r.status_code == 422


def test_role_checks_and_revocation(context):
    client, _, _, admin, analyst, reviewer, viewer = context
    assert client.get(f"{API}/documents", headers=headers(viewer)).status_code == 200
    assert client.get(f"{API}/users", headers=headers(viewer)).status_code == 403
    assert (
        client.get(f"{API}/audit-events", headers=headers(analyst)).status_code == 403
    )
    for user in (reviewer, viewer):
        assert (
            client.post(
                f"{API}/jobs",
                headers=headers(user),
                json={"kind": "EXTRACT", "document_id": 1},
            ).status_code
            == 403
        )
    assert (
        client.post(
            f"{API}/anomalies/1/review",
            headers=headers(analyst),
            json={"decision": "ACCEPT", "note": "Test"},
        ).status_code
        == 403
    )
    old = headers(analyst)
    r = client.patch(
        f"{API}/users/{analyst.id}",
        headers=headers(admin),
        json={"role": "VIEWER", "is_active": False},
    )
    assert r.status_code == 200
    assert client.get(f"{API}/documents", headers=old).status_code == 401
    assert login(client, analyst.email).status_code == 401
    assert (
        client.patch(
            f"{API}/users/{admin.id}",
            headers=headers(admin),
            json={"role": "VIEWER", "is_active": False},
        ).status_code
        == 409
    )


def test_login_lockout(context):
    client, sessions, _, _, analyst, *_ = context
    for _ in range(5):
        assert login(client, analyst.email, "wrong-password").status_code == 401
    assert login(client, analyst.email).status_code == 401
    with sessions() as db:
        user = db.get(User, analyst.id)
        assert user.failed_attempts == 5 and user.locked_until is not None


def test_logout_and_password_change(context):
    client, _, _, _, analyst, *_ = context
    old = headers(analyst)
    assert client.post(f"{API}/auth/logout", headers=old).status_code == 204
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    new_login = login(client, analyst.email)
    assert new_login.status_code == 200
    session_headers = {"Authorization": f"Bearer {new_login.json()['access_token']}"}
    changed = "new-test-password-123456"
    r = client.post(
        f"{API}/auth/change-password",
        headers=session_headers,
        json={"current_password": TEST_PASSWORD, "new_password": changed},
    )
    assert r.status_code == 204, r.text
    assert client.get(f"{API}/auth/me", headers=session_headers).status_code == 401
    assert login(client, analyst.email).status_code == 401
    assert login(client, analyst.email, changed).status_code == 200


def test_revoked_requester_job_fails(context):
    from uuid import UUID

    client, sessions, storage, admin, analyst, *_ = context
    r = client.post(
        f"{API}/jobs",
        headers=headers(analyst),
        json={"kind": "EXTRACT", "document_id": 1},
    )
    assert r.status_code == 202
    job_id = r.json()["id"]
    assert r.json()["created_by"] == analyst.id
    client.patch(
        f"{API}/users/{analyst.id}",
        headers=headers(admin),
        json={"role": "VIEWER", "is_active": False},
    )
    execute_job(UUID(job_id), sessions, storage, DisabledProvider)
    result = client.get(f"{API}/jobs/{job_id}", headers=headers(admin)).json()
    assert result["status"] == "FAILED"
    assert result["error_code"] == "INVALID_INPUT"


def test_review_report_and_audit(context, tmp_path):
    client, sessions, _, admin, analyst, reviewer, viewer = context
    directory = tmp_path / "data"
    generate(directory)
    ids = []
    for name, kind in [
        ("purchase_orders.csv", "PURCHASE_ORDER"),
        ("goods_receipts.csv", "GOODS_RECEIPT"),
        ("invoices.csv", "INVOICE"),
        ("resubmissions.csv", "INVOICE"),
    ]:
        r = client.post(
            f"{API}/documents",
            headers=headers(analyst),
            files={"file": (name, (directory / name).read_bytes(), "text/csv")},
            data={"document_type": kind},
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    r = client.post(
        f"{API}/reconciliations", headers=headers(analyst), json={"document_ids": ids}
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    base = f"{API}/reconciliations/{run_id}"
    anomalies = client.get(f"{base}/anomalies", headers=headers(viewer)).json()
    assert len(anomalies) == 7
    aid = anomalies[0]["id"]
    body = {"decision": "ACCEPT", "note": "Reviewed source evidence"}
    r = client.post(
        f"{API}/anomalies/{aid}/review", headers=headers(reviewer), json=body
    )
    assert r.status_code == 201, r.text
    review = r.json()
    assert review["reviewer_id"] == reviewer.id
    assert (
        client.post(
            f"{API}/anomalies/{aid}/review", headers=headers(reviewer), json=body
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{API}/anomalies/{aid}/review",
            headers=headers(reviewer),
            json={"decision": "REJECT", "note": "Change"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{API}/anomalies/{anomalies[1]['id']}/review",
            headers=headers(reviewer),
            json={
                "decision": "ACCEPT",
                "note": "Incorrect reference",
                "explanation_id": 2147483647,
            },
        ).status_code
        == 409
    )
    assert client.get(f"{base}/anomalies", headers=headers(viewer)).json() == anomalies
    assert client.post(f"{base}/reports", headers=headers(viewer)).status_code == 403
    report = client.post(f"{base}/reports", headers=headers(analyst))
    assert report.status_code == 201, report.text
    data = report.json()
    assert data["snapshot"]["review_counts"] == {"PENDING": 6, "ACCEPT": 1, "REJECT": 0}
    assert data["snapshot"]["anomaly_count"] == 7
    assert (
        client.get(f"{API}/reports/{data['id']}", headers=headers(viewer)).json()
        == data
    )
    client.post(
        f"{API}/anomalies/{anomalies[1]['id']}/review",
        headers=headers(reviewer),
        json={"decision": "REJECT", "note": "Needs follow-up"},
    )
    assert (
        client.get(f"{API}/reports/{data['id']}", headers=headers(viewer)).json()
        == data
    )
    assert client.get(f"{base}/review-summary", headers=headers(viewer)).json()[
        "review_counts"
    ] == {"PENDING": 5, "ACCEPT": 1, "REJECT": 1}
    audit = client.get(
        f"{API}/audit-events",
        headers=headers(admin),
        params={"action": "ANOMALY_REVIEWED"},
    ).json()
    assert any(
        e["actor_id"] == reviewer.id and e["resource_id"] == str(aid) for e in audit
    )
    assert client.get(f"{API}/audit-events", headers=headers(viewer)).status_code == 403
    with sessions() as db:
        assert db.get(ReconciliationAnomaly, aid).code == anomalies[0]["code"]


def test_document_delete_permissions_and_audit(context):
    from app.models.auth import AuditEvent

    client, sessions, storage, admin, analyst, reviewer, viewer = context
    url = f"{API}/documents"
    response = client.post(
        url,
        headers=headers(analyst),
        files={"file": ("wrong-type.csv", b"a,b\n1,2\n", "text/csv")},
        data={"document_type": "PURCHASE_ORDER"},
    )
    assert response.status_code == 201
    doc_id = response.json()["id"]
    path = f"{url}/{doc_id}"
    assert client.delete(path).status_code == 401
    for user in (viewer, reviewer):
        assert client.delete(path, headers=headers(user)).status_code == 403
    assert client.delete(path, headers=headers(analyst)).status_code == 204
    assert client.delete(path, headers=headers(admin)).status_code == 204
    assert client.delete(f"{url}/-1", headers=headers(admin)).status_code == 404
    assert all(
        d["id"] != doc_id for d in client.get(url, headers=headers(admin)).json()
    )
    detail = client.get(path, headers=headers(admin)).json()
    assert detail["archived_at"] is not None and detail["status"] == "PARSED"
    assert client.get(f"{path}/preview", headers=headers(admin)).status_code == 200
    with sessions() as db:
        events = db.scalars(
            select(AuditEvent).where(
                AuditEvent.action == "DOCUMENT_DELETED",
                AuditEvent.resource_id == str(doc_id),
            )
        ).all()
        assert len(events) == 1 and events[0].actor_id == analyst.id
