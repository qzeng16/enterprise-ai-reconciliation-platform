from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import UUID, uuid4

import httpx
import pytest
from auth_support import authenticate_client
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from test_ai_workflow import FixtureProvider

from app.api.v1.documents import get_storage
from app.api.v1.jobs import get_publisher
from app.db.session import SessionLocal, engine, get_db
from app.integrations.llm.provider import (
    AIProviderError,
    DisabledProvider,
    OpenAIProvider,
)
from app.integrations.storage.local import LocalStorage
from app.main import app
from app.models import Document
from app.models.job import ProcessingJob
from app.schemas.ai import ExtractionOutput
from app.schemas.document import DocumentType
from app.schemas.job import ExtractJob
from app.services.document_service import DocumentService
from app.services.job_service import (
    claim,
    db_now,
    dispatch_due,
    find_job,
    finish,
    submit,
)
from app.tasks import worker
from app.tasks.worker import execute_job, perform
from scripts.generate_synthetic_data import generate as generate_csv
from scripts.generate_synthetic_pdfs import generate as generate_pdf

JOBS = "/api/v1/jobs"


@pytest.fixture
def context(tmp_path, monkeypatch):
    storage = LocalStorage(tmp_path / "store")
    published = []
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
            app.dependency_overrides, get_publisher, lambda: published.append
        )
        try:
            with TestClient(app) as client:
                authenticate_client(client, connection, monkeypatch)
                yield client, sessions, storage, published
        finally:
            transaction.rollback()


def post_job(client, payload, status=202):
    response = client.post(JOBS, json=payload)
    assert response.status_code == status, response.text
    return UUID(response.json()["id"])


def view(client, job_id):
    response = client.get(f"{JOBS}/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()


def upload_csvs(client, directory):
    generate_csv(directory)
    ids = []
    for filename, kind in [
        ("purchase_orders.csv", "PURCHASE_ORDER"),
        ("goods_receipts.csv", "GOODS_RECEIPT"),
        ("invoices.csv", "INVOICE"),
        ("resubmissions.csv", "INVOICE"),
    ]:
        response = client.post(
            "/api/v1/documents",
            files={"file": (filename, (directory / filename).read_bytes(), "text/csv")},
            data={"document_type": kind},
        )
        assert response.status_code == 201
        ids.append(response.json()["id"])
    return ids


def due(sessions, job_id, *, expired_lease=False):
    with sessions() as db:
        job = find_job(db, job_id)
        past = db_now(db) - timedelta(seconds=1)
        if expired_lease:
            job.lease_until = past
        else:
            job.available_at = past
            job.dispatch_after = past
        db.commit()


def test_reconciliation_job_end_to_end(context, tmp_path):
    client, sessions, storage, published = context
    ids = upload_csvs(client, tmp_path / "csv")
    payload = {"kind": "RECONCILE", "document_ids": ids}
    job_id = post_job(client, payload)
    assert view(client, job_id)["status"] == "PENDING"
    assert published == [job_id]
    assert post_job(client, payload, 200) == job_id
    assert published == [job_id]
    execute_job(job_id, sessions, storage, DisabledProvider)
    body = view(client, job_id)
    assert body["status"] == "SUCCEEDED"
    assert body["attempt_count"] == 1
    run_id = body["result"]["resource_id"]
    result = client.get(f"/api/v1/reconciliations/{run_id}").json()
    assert (
        result["invoice_count"],
        result["matched_count"],
        result["anomaly_count"],
    ) == (13, 6, 7)
    execute_job(job_id, sessions, storage, DisabledProvider)
    assert view(client, job_id) == body
    assert client.post(f"{JOBS}/{job_id}/retry").status_code == 409
    other = post_job(client, {"kind": "RECONCILE", "document_ids": ids[::-1]})
    assert other != job_id


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "UNKNOWN"},
        {"kind": "EXTRACT", "document_id": 0},
        {"kind": "EXPLAIN", "anomaly_id": "1"},
        {"kind": "RECONCILE", "document_ids": []},
        {"kind": "RECONCILE", "document_ids": [1, 1]},
        {"kind": "EXTRACT", "document_id": 1, "extra": True},
    ],
)
def test_invalid_requests(context, payload):
    client, _, _, published = context
    assert client.post(JOBS, json=payload).status_code == 422
    assert not published


def test_unknown_job(context):
    client, _, _, _ = context
    assert client.get(f"{JOBS}/{uuid4()}").status_code == 404
    assert client.post(f"{JOBS}/{uuid4()}/retry").status_code == 404
    assert client.get(f"{JOBS}/invalid").status_code == 422


def test_broker_failure_and_later_dispatch_recovery(context, monkeypatch):
    client, sessions, _, published = context

    def fail(_job_id):
        raise ConnectionError("broker unavailable")

    monkeypatch.setitem(app.dependency_overrides, get_publisher, lambda: fail)
    job_id = post_job(client, {"kind": "EXTRACT", "document_id": 2147483647})
    assert view(client, job_id)["status"] == "PENDING"
    with sessions() as db:
        assert dispatch_due(db, published.append, job_id=job_id) == (0, 0)
    due(sessions, job_id)
    with sessions() as db:
        assert dispatch_due(db, published.append, job_id=job_id) == (1, 0)
    assert published == [job_id]


def test_permanent_error_and_manual_retry(context):
    client, sessions, storage, _ = context
    job_id = post_job(client, {"kind": "EXTRACT", "document_id": 2147483647})
    execute_job(job_id, sessions, storage, DisabledProvider)
    failed = view(client, job_id)
    assert failed["status"] == "FAILED"
    assert failed["error_code"] == "RESOURCE_NOT_FOUND"
    assert failed["attempt_count"] == failed["total_attempts"] == 1
    response = client.post(f"{JOBS}/{job_id}/retry")
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "PENDING"
    assert body["attempt_count"] == 0
    assert body["total_attempts"] == body["manual_retry_count"] == 1


def test_transient_failure_waits_and_retries(context, monkeypatch):
    client, sessions, storage, published = context
    job_id = post_job(client, {"kind": "EXTRACT", "document_id": 1})
    calls = []

    def fake_perform(*args):
        calls.append(1)
        if len(calls) == 1:
            raise AIProviderError("temporary", retryable=True)
        return {"resource_type": "extraction", "resource_id": 10}

    monkeypatch.setattr(worker, "perform", fake_perform)
    execute_job(job_id, sessions, storage, DisabledProvider)
    body = view(client, job_id)
    assert body["status"] == "RETRY_WAIT"
    assert body["error_code"] == "PROVIDER_ERROR"
    assert body["attempt_count"] == 1
    execute_job(job_id, sessions, storage, DisabledProvider)
    assert len(calls) == 1
    due(sessions, job_id)
    with sessions() as db:
        assert dispatch_due(db, published.append, job_id=job_id) == (1, 0)
    execute_job(job_id, sessions, storage, DisabledProvider)
    assert view(client, job_id)["status"] == "SUCCEEDED"
    assert view(client, job_id)["attempt_count"] == 2


def test_retry_budget_exhaustion(context, monkeypatch):
    client, sessions, storage, _ = context
    job_id = post_job(client, {"kind": "EXTRACT", "document_id": 1})

    def fail(*args):
        raise AIProviderError("temporary", retryable=True)

    monkeypatch.setattr(worker, "perform", fail)
    maximum = view(client, job_id)["max_attempts"]
    for _ in range(maximum):
        execute_job(job_id, sessions, storage, DisabledProvider)
        due(sessions, job_id)
    body = view(client, job_id)
    assert body["status"] == "FAILED"
    assert body["attempt_count"] == maximum
    execute_job(job_id, sessions, storage, DisabledProvider)
    assert view(client, job_id)["total_attempts"] == maximum


def test_expired_lease_recovery_fences_stale_worker(context):
    client, sessions, _, published = context
    job_id = post_job(client, {"kind": "EXTRACT", "document_id": 1})
    with sessions() as db:
        old = claim(db, job_id)
    assert old is not None
    with sessions() as db:
        assert claim(db, job_id) is None
    due(sessions, job_id, expired_lease=True)
    with sessions() as db:
        assert dispatch_due(db, published.append, job_id=job_id) == (1, 0)
        new = claim(db, job_id)
    assert new and new.token != old.token
    with sessions() as db:
        assert not finish(
            db, old, result={"resource_type": "extraction", "resource_id": 1}
        )
    with sessions() as db:
        assert finish(db, new, result={"resource_type": "extraction", "resource_id": 2})
    assert view(client, job_id)["result"]["resource_id"] == 2
    assert view(client, job_id)["attempt_count"] == 2


def test_expired_final_attempt_is_terminal(context):
    client, sessions, _, published = context
    job_id = post_job(client, {"kind": "EXPLAIN", "anomaly_id": 1})
    with sessions() as db:
        job = find_job(db, job_id)
        job.max_attempts = 1
        db.commit()
        assert claim(db, job_id)
    due(sessions, job_id, expired_lease=True)
    with sessions() as db:
        assert dispatch_due(db, published.append, job_id=job_id) == (0, 0)
    body = view(client, job_id)
    assert body["status"] == "FAILED" and body["error_code"] == "WORKER_LOST"


def test_crash_after_ai_artifact_commit_reuses_artifact(context, tmp_path):
    client, sessions, storage, _ = context
    directory = generate_pdf(tmp_path / "pdf")
    provider = FixtureProvider(directory)
    uploaded = client.post(
        "/api/v1/documents",
        files={
            "file": (
                "invoice.pdf",
                (directory / "invoice.pdf").read_bytes(),
                "application/pdf",
            )
        },
        data={"document_type": "INVOICE"},
    )
    assert uploaded.status_code == 201
    doc_id = uploaded.json()["id"]
    job_id = post_job(client, {"kind": "EXTRACT", "document_id": doc_id})
    with sessions() as db:
        claimed = claim(db, job_id)
    with sessions() as db:
        original = perform(db, claimed, storage, provider)
    # Worker dies after committing the artifact but before updating the job.
    due(sessions, job_id, expired_lease=True)
    execute_job(job_id, sessions, storage, lambda: provider)
    body = view(client, job_id)
    assert body["status"] == "SUCCEEDED"
    assert body["result"] == original
    assert body["total_attempts"] == 2
    assert provider.calls == 1


def test_explain_job_and_filter(context, tmp_path):
    client, sessions, storage, _ = context
    ids = upload_csvs(client, tmp_path / "csv")
    run_job = post_job(client, {"kind": "RECONCILE", "document_ids": ids})
    execute_job(run_job, sessions, storage, DisabledProvider)
    run_id = view(client, run_job)["result"]["resource_id"]
    anomaly = client.get(f"/api/v1/reconciliations/{run_id}/anomalies").json()[0]
    job_id = post_job(client, {"kind": "EXPLAIN", "anomaly_id": anomaly["id"]})
    provider = FixtureProvider(generate_pdf(tmp_path / "pdf"))
    before = client.get(f"/api/v1/reconciliations/{run_id}/anomalies").json()
    execute_job(job_id, sessions, storage, lambda: provider)
    result = view(client, job_id)
    assert result["status"] == "SUCCEEDED"
    assert result["result"]["resource_type"] == "explanation"
    assert client.get(f"/api/v1/reconciliations/{run_id}/anomalies").json() == before
    filtered = client.get(
        JOBS, params={"kind": "EXPLAIN", "status": "SUCCEEDED"}
    ).json()
    assert str(job_id) in {row["id"] for row in filtered}


@pytest.mark.parametrize("status, retryable", [(401, False), (429, True), (503, True)])
def test_provider_retry_classification(status, retryable):
    provider = OpenAIProvider(
        "test-key",
        "gpt-4.1-mini",
        httpx.MockTransport(lambda request: httpx.Response(status)),
    )
    with pytest.raises(AIProviderError) as exc:
        provider.generate(ExtractionOutput, "", {}, "test", 10)
    assert exc.value.retryable is retryable


def test_concurrent_duplicate_submission_and_claim(tmp_path):
    storage = LocalStorage(tmp_path)
    doc_id = None
    job_id = None
    try:
        with SessionLocal() as db:
            document, _ = DocumentService(db, storage).upload(
                "concurrency.csv", DocumentType.INVOICE, b"sku,quantity\nA,1\n"
            )
            doc_id = document.id
        request = ExtractJob(kind="EXTRACT", document_id=doc_id)
        barrier = Barrier(2, timeout=10)

        def submitter():
            with SessionLocal() as db:
                barrier.wait()
                job, created = submit(db, request)
                return job.id, created

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = list(pool.map(lambda _: submitter(), range(2)))
        job_id = a[0]
        assert a[0] == b[0]
        assert sorted([a[1], b[1]]) == [False, True]
        barrier = Barrier(2, timeout=10)

        def claimer():
            with SessionLocal() as db:
                barrier.wait()
                return claim(db, job_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: claimer(), range(2)))
        assert sum(c is not None for c in claims) == 1
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(ProcessingJob)
                    .where(ProcessingJob.id == job_id)
                )
                == 1
            )
    finally:
        with SessionLocal() as db:
            if job_id is not None:
                db.execute(delete(ProcessingJob).where(ProcessingJob.id == job_id))
            if doc_id is not None:
                db.execute(delete(Document).where(Document.id == doc_id))
            db.commit()


def test_delete_blocks_active_jobs_and_preserves_completed_run(context, tmp_path):
    client, sessions, storage, _ = context
    ids = upload_csvs(client, tmp_path / "csv")
    payload = {"kind": "RECONCILE", "document_ids": ids}
    job_id = post_job(client, payload)
    path = f"/api/v1/documents/{ids[0]}"
    assert client.delete(path).status_code == 409
    execute_job(job_id, sessions, storage, DisabledProvider)
    run_id = view(client, job_id)["result"]["resource_id"]
    before = client.get(f"/api/v1/reconciliations/{run_id}").json()
    assert client.delete(path).status_code == 204
    assert client.get(path).json()["archived_at"] is not None
    assert client.get(f"{path}/preview").status_code == 200
    assert client.get(f"/api/v1/reconciliations/{run_id}").json() == before
    assert client.post(JOBS, json=payload).status_code == 409
    assert (
        client.post("/api/v1/reconciliations", json={"document_ids": ids}).status_code
        == 422
    )


def test_delete_allows_failed_job_but_prevents_retry(context, tmp_path):
    client, sessions, storage, _ = context
    ids = upload_csvs(client, tmp_path / "csv")
    payload = {"kind": "RECONCILE", "document_ids": [ids[0]]}
    job_id = post_job(client, payload)
    execute_job(job_id, sessions, storage, DisabledProvider)
    assert view(client, job_id)["status"] == "FAILED"
    assert client.delete(f"/api/v1/documents/{ids[0]}").status_code == 204
    assert client.post(f"{JOBS}/{job_id}/retry").status_code == 409
    assert view(client, job_id)["status"] == "FAILED"


def test_deleted_pdf_cannot_start_extraction(context, tmp_path):
    client, _, storage, _ = context
    generate_pdf(tmp_path / "pdf")
    pdf = next((tmp_path / "pdf").glob("*.pdf"))
    response = client.post(
        "/api/v1/documents",
        files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
        data={"document_type": "INVOICE"},
    )
    assert response.status_code == 201
    doc_id = response.json()["id"]
    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 204
    assert (
        client.post(JOBS, json={"kind": "EXTRACT", "document_id": doc_id}).status_code
        == 409
    )
    assert client.post(f"/api/v1/documents/{doc_id}/extraction").status_code == 409
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/extraction/review", json={"decision": "ACCEPT"}
        ).status_code
        == 409
    )
