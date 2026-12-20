import logging
from unittest.mock import patch
from uuid import uuid4

import pytest
from auth_support import TEST_CONFIG, seed_user
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.auth_config import get_auth_settings
from app.core.observability import RequestMetrics, event
from app.core.security import create_access_token
from app.db.session import engine, get_db
from app.main import app
from app.models.ai import DocumentExtraction
from app.models.document import Document
from app.schemas.auth import Role
from app.schemas.job import ExplainJob
from app.services.job_service import claim, db_now, finish, submit
from app.services.operations import (
    ai_metrics,
    alerts,
    estimate_cost,
    job_metrics,
    redis_metrics,
)


@pytest.fixture
def db_context(monkeypatch):
    with engine.connect() as conn:
        tx = conn.begin()

        def override_db():
            with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
        monkeypatch.setitem(
            app.dependency_overrides, get_auth_settings, lambda: TEST_CONFIG
        )
        with Session(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as db:
            yield db
        tx.rollback()


def test_metrics_bounded_window():
    metrics = RequestMetrics(capacity=3, window=10)
    for time, status, latency in [
        (1, 200, 5),
        (2, 503, 10),
        (3, 404, 20),
        (4, 200, 30),
    ]:
        metrics.record(status, latency, time)
    data = metrics.snapshot(4)
    assert data["sample_capped"] is True
    assert data["requests_since_start"] == 4
    assert data["sample_requests"] == 3
    assert data["server_errors"] == data["client_errors"] == 1
    assert data["p95_latency_ms"] == 30
    assert metrics.snapshot(14)["sample_requests"] == 0
    assert metrics.snapshot(14)["sample_capped"] is False


def test_request_id_and_no_raw_query():
    with patch("app.core.observability.event") as emit:
        res = TestClient(app).get(
            "/unknown-secret?password=private", headers={"X-Request-ID": "attacker"}
        )
    assert res.status_code == 404
    assert len(res.headers["X-Request-ID"]) == 32
    assert res.headers["X-Request-ID"] != "attacker"
    fields = emit.call_args.kwargs
    assert fields["route"] == "[unmatched]"
    assert "private" not in str(fields)
    assert "unknown-secret" not in str(fields)


def test_event_allowlist():
    with patch("app.core.observability.logger") as logger:
        event("test", route="/fixed", password="secret", payload={"token": "sensitive"})
    assert "secret" not in logger.info.call_args.args[0]
    assert "sensitive" not in logger.info.call_args.args[0]
    assert logger.level != logging.NOTSET


def test_admin_and_viewer_metrics(db_context):
    with (
        TestClient(app) as client,
        patch(
            "app.services.operations.redis_metrics",
            return_value={"status": "connected", "default_priority_queue_depth": 0},
        ),
    ):
        assert client.get("/api/v1/ops/metrics").status_code == 401
        viewer = seed_user(db_context, Role.VIEWER)
        client.headers["Authorization"] = (
            f"Bearer {create_access_token(viewer, TEST_CONFIG)}"
        )
        assert client.get("/api/v1/ops/metrics").status_code == 403
        admin = seed_user(db_context)
        client.headers["Authorization"] = (
            f"Bearer {create_access_token(admin, TEST_CONFIG)}"
        )
        response = client.get("/api/v1/ops/metrics")
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        snapshot = response.json()
        assert snapshot["database"] == "connected"
        assert set(snapshot) == {
            "observed_at",
            "database",
            "api",
            "jobs",
            "redis",
            "ai",
            "alerts",
        }
        assert "email" not in response.text


def test_job_metrics_uses_durable_state(db_context):
    db = db_context
    now = db_now(db)
    before = job_metrics(db, now)
    pending, _ = submit(db, ExplainJob(kind="EXPLAIN", anomaly_id=987654321))
    after = job_metrics(db, db_now(db))
    assert after["due_jobs"] == before["due_jobs"] + 1
    claimed = claim(db, pending.id)
    assert claimed is not None
    assert (
        job_metrics(db, db_now(db))["states"]["RUNNING"]
        == before["states"]["RUNNING"] + 1
    )
    assert finish(db, claimed, error=("TEST", "synthetic failure"))
    after = job_metrics(db, db_now(db))
    assert after["terminal_jobs"] == before["terminal_jobs"] + 1
    assert after["failed_jobs"] == before["failed_jobs"] + 1
    assert after["mean_final_attempt_seconds"] is not None


def test_ai_metrics_sql_executes(db_context, monkeypatch):
    db = db_context
    model_name = "synthetic-" + uuid4().hex
    doc = Document(
        filename="synthetic.pdf",
        document_type="INVOICE",
        content_type="application/pdf",
        storage_key="test/" + uuid4().hex,
        file_size=1,
        checksum="a" * 64,
    )
    db.add(doc)
    db.flush()
    db.add(
        DocumentExtraction(
            document_id=doc.id,
            checksum=doc.checksum,
            status="PENDING_REVIEW",
            normalized_rows=[],
            evidence=[],
            usage={
                "model": model_name,
                "input_tokens": 123,
                "output_tokens": 45,
                "latency_ms": 12,
            },
        )
    )
    db.flush()
    monkeypatch.delenv("AI_COST_RATES_JSON", raising=False)
    data = ai_metrics(db, db_now(db))
    assert data["coverage"] == "persisted_ai_artifacts_only"
    row = next(row for row in data["models"] if row["model"] == model_name)
    assert row == {
        "model": model_name,
        "stored_artifacts": 1,
        "input_tokens": 123,
        "output_tokens": 45,
        "mean_latency_ms": 12.0,
        "estimated_cost_usd": None,
    }


def test_estimated_cost_is_opt_in(monkeypatch):
    monkeypatch.delenv("AI_COST_RATES_JSON", raising=False)
    assert estimate_cost("test", 100, 100) is None
    monkeypatch.setenv(
        "AI_COST_RATES_JSON",
        '{"test":{"input_per_million_usd":1,"output_per_million_usd":2}}',
    )
    assert estimate_cost("test", 100, 100) == "0.000300"
    assert estimate_cost("unknown", 1, 1) is None
    monkeypatch.setenv(
        "AI_COST_RATES_JSON",
        '{"test":{"input_per_million_usd":"NaN","output_per_million_usd":2}}',
    )
    assert estimate_cost("test", 1, 1) is None


def test_redis_failure_does_not_leak_connection_url():
    from redis.exceptions import ConnectionError

    with patch(
        "app.services.operations.Redis.from_url",
        side_effect=ConnectionError("redis://secret"),
    ):
        assert redis_metrics() == {
            "status": "unavailable",
            "default_priority_queue_depth": None,
        }


def test_alert_thresholds():
    api = {"sample_requests": 20, "server_error_rate": 0.05, "p95_latency_ms": 1000}
    jobs = {
        "due_jobs": 20,
        "oldest_due_seconds": 120,
        "expired_leases": 1,
        "terminal_jobs": 5,
        "failure_rate": 0.2,
    }
    broker = {"status": "unavailable"}
    assert {a["code"] for a in alerts(api, jobs, broker)} == {
        "REDIS_UNAVAILABLE",
        "EXPIRED_JOB_LEASE",
        "JOB_BACKLOG",
        "STALE_JOB",
        "JOB_FAILURE_RATE",
        "API_ERROR_RATE",
        "API_P95_LATENCY",
    }
    api["sample_requests"] = 19
    jobs["terminal_jobs"] = 4
    assert "API_ERROR_RATE" not in {a["code"] for a in alerts(api, jobs, broker)}
    assert "JOB_FAILURE_RATE" not in {a["code"] for a in alerts(api, jobs, broker)}
