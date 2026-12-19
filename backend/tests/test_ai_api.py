import json

import pytest
from auth_support import authenticate_client
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_ai_workflow import FixtureProvider, candidate, usage

from app.api.v1.ai import get_provider
from app.api.v1.documents import get_storage
from app.db.session import engine, get_db
from app.integrations.llm.provider import DisabledProvider, StructuredResult
from app.integrations.storage.local import LocalStorage
from app.main import app
from app.schemas.ai import ExtractionOutput
from scripts.generate_synthetic_pdfs import generate

DOCUMENTS = "/api/v1/documents"
RUNS = "/api/v1/reconciliations"
ANOMALIES = "/api/v1/anomalies"


@pytest.fixture
def context(tmp_path, monkeypatch):
    directory = generate(tmp_path / "fixtures")
    provider = FixtureProvider(directory)
    with engine.connect() as connection:
        transaction = connection.begin()

        def override_db():
            with Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,
            ) as session:
                yield session

        monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
        monkeypatch.setitem(
            app.dependency_overrides,
            get_storage,
            lambda: LocalStorage(tmp_path / "store"),
        )
        monkeypatch.setitem(app.dependency_overrides, get_provider, lambda: provider)
        try:
            with TestClient(app) as client:
                authenticate_client(client, connection, monkeypatch)
                yield client, directory, provider
        finally:
            transaction.rollback()


def upload(client, directory, filename, kind):
    response = client.post(
        DOCUMENTS,
        files={
            "file": (filename, (directory / filename).read_bytes(), "application/pdf")
        },
        data={"document_type": kind},
    )
    assert response.status_code == 201, response.text
    assert response.json()["content_type"] == "application/pdf"
    assert response.json()["row_count"] == 0
    return response.json()["id"]


def extract(client, doc_id):
    response = client.post(f"{DOCUMENTS}/{doc_id}/extraction")
    assert response.status_code == 201, response.text
    return response.json()


def review(client, doc_id, decision="ACCEPT"):
    return client.post(
        f"{DOCUMENTS}/{doc_id}/extraction/review", json={"decision": decision}
    )


def test_end_to_end_pdf_reconciliation_and_explanation(context):
    client, directory, provider = context
    docs = json.loads((directory / "ground_truth.json").read_text())["documents"]
    ids = [
        upload(client, directory, doc["filename"], doc["document_type"]) for doc in docs
    ]
    for doc_id in ids:
        assert client.get(f"{DOCUMENTS}/{doc_id}/pdf-text").status_code == 200
        result = extract(client, doc_id)
        assert result["status"] == "PENDING_REVIEW"
        assert result["usage"]["provider"] == "fake-test"
        assert client.get(f"{DOCUMENTS}/{doc_id}/validation").status_code == 409
    rejected = client.post(RUNS, json={"document_ids": ids})
    assert rejected.status_code == 422, rejected.text
    for doc_id in ids:
        accepted = review(client, doc_id)
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["status"] == "ACCEPTED"
        assert accepted.json()["reviewed_at"]
        assert client.get(f"{DOCUMENTS}/{doc_id}/validation").json()["valid"]
        assert client.get(f"{DOCUMENTS}/{doc_id}/preview").json()["row_count"] == 1
    run = client.post(RUNS, json={"document_ids": ids})
    assert run.status_code == 201, run.text
    assert run.json()["invoice_count"] == 1
    assert run.json()["exception_count"] == 1
    path = f"{RUNS}/{run.json()['id']}/anomalies"
    before = client.get(path).json()
    assert len(before) == 1 and before[0]["code"] == "PRICE_MISMATCH"
    endpoint = f"{ANOMALIES}/{before[0]['id']}/explanation"
    response = client.post(endpoint)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["suggestions"][0]["evidence_ids"] == [1]
    assert data["usage"]["provider"] == "fake-test"
    assert client.get(endpoint).json() == data
    repeated = client.post(endpoint)
    assert repeated.status_code == 200 and repeated.json() == data
    assert provider.calls == 4
    assert client.get(path).json() == before


def test_extraction_replay_does_not_call_provider_again(context):
    client, directory, provider = context
    doc_id = upload(client, directory, "invoice.pdf", "INVOICE")
    initial = extract(client, doc_id)
    repeated = client.post(f"{DOCUMENTS}/{doc_id}/extraction")
    assert repeated.status_code == 200
    assert repeated.json() == initial
    assert provider.calls == 1


def test_rejection_is_final(context):
    client, directory, _ = context
    doc_id = upload(client, directory, "invoice.pdf", "INVOICE")
    extract(client, doc_id)
    rejected = review(client, doc_id, "REJECT")
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"
    assert review(client, doc_id, "REJECT").status_code == 200
    assert review(client, doc_id).status_code == 409
    assert client.post(RUNS, json={"document_ids": [doc_id]}).status_code == 422


def test_disabled_provider_fails_without_creating_record(context, monkeypatch):
    client, directory, _ = context
    monkeypatch.setitem(app.dependency_overrides, get_provider, DisabledProvider)
    doc_id = upload(client, directory, "invoice.pdf", "INVOICE")
    assert client.post(f"{DOCUMENTS}/{doc_id}/extraction").status_code == 503
    assert client.get(f"{DOCUMENTS}/{doc_id}/extraction").status_code == 404


def test_bad_model_output_does_not_persist(context, monkeypatch):
    client, directory, provider = context

    class BadProvider:
        def generate(self, schema, *args):
            row = provider.answers["documents"][-1]["rows"][0]
            value = candidate(row)
            value["rows"][0]["fields"][0]["quote"] = "not in source"
            return StructuredResult(ExtractionOutput.model_validate(value), usage())

    monkeypatch.setitem(app.dependency_overrides, get_provider, BadProvider)
    doc_id = upload(client, directory, "invoice.pdf", "INVOICE")
    assert client.post(f"{DOCUMENTS}/{doc_id}/extraction").status_code == 502
    assert client.get(f"{DOCUMENTS}/{doc_id}/extraction").status_code == 404


def test_corrupted_pdf_cannot_be_accepted(context, tmp_path):
    client, directory, _ = context
    doc_id = upload(client, directory, "invoice.pdf", "INVOICE")
    extract(client, doc_id)
    (stored,) = (tmp_path / "store").iterdir()
    stored.write_bytes(b"corrupted")
    assert review(client, doc_id).status_code == 500
    assert client.get(f"{DOCUMENTS}/{doc_id}/extraction").json()["status"] == (
        "PENDING_REVIEW"
    )


def test_unknown_resources_and_csv_conflicts(context):
    client, _, _ = context
    assert client.post(f"{DOCUMENTS}/-1/extraction").status_code == 404
    assert client.post(f"{ANOMALIES}/-1/explanation").status_code == 404
    response = client.post(
        DOCUMENTS,
        files={"file": ("file.csv", b"sku,quantity\nA,1\n", "text/csv")},
        data={"document_type": "INVOICE"},
    )
    doc_id = response.json()["id"]
    assert client.post(f"{DOCUMENTS}/{doc_id}/extraction").status_code == 409
    assert client.get(f"{DOCUMENTS}/{doc_id}/pdf-text").status_code == 409
