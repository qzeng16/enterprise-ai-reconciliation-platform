from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import pytest
from auth_support import authenticate_client
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.documents import get_storage
from app.db.session import SessionLocal, engine, get_db
from app.integrations.storage.local import LocalStorage
from app.main import app
from app.models import Document
from app.models.reconciliation import (
    ReconciliationAnomaly,
    ReconciliationInvoice,
    ReconciliationRun,
    ReconciliationSource,
)
from app.schemas.document import DocumentType
from app.services import reconciliation_service
from app.services.document_service import DocumentService
from app.services.reconciliation_service import ReconciliationService
from scripts.generate_synthetic_data import generate

URL = "/api/v1/reconciliations"
DOCUMENTS = "/api/v1/documents"
FILES = (
    ("purchase_orders.csv", "PURCHASE_ORDER"),
    ("goods_receipts.csv", "GOODS_RECEIPT"),
    ("invoices.csv", "INVOICE"),
    ("resubmissions.csv", "INVOICE"),
)


@pytest.fixture
def client(tmp_path, monkeypatch):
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
        try:
            with TestClient(app) as test_client:
                authenticate_client(test_client, connection, monkeypatch)
                yield test_client
        finally:
            transaction.rollback()


def upload(client, name, kind, content):
    response = client.post(
        DOCUMENTS,
        files={"file": (name, content, "text/csv")},
        data={"document_type": kind},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def ids(client, tmp_path):
    directory = tmp_path / "fixtures"
    generate(directory)
    return [
        upload(client, name, kind, (directory / name).read_bytes())
        for name, kind in FILES
    ]


def create(client, ids, status=201):
    result = client.post(URL, json={"document_ids": ids})
    assert result.status_code == status, result.text
    return result.json()


def test_full_workflow_persists_results_and_evidence(client, ids):
    run = create(client, ids)
    assert run["invoice_count"] == 13
    assert run["matched_count"] == 6
    assert run["exception_count"] == 7
    assert run["anomaly_count"] == 7
    assert run["status"] == "COMPLETED"
    base = f"{URL}/{run['id']}"
    detail = client.get(base).json()
    assert [s["document_id"] for s in detail["sources"]] == ids
    assert [s["row_count"] for s in detail["sources"]] == [9, 10, 12, 1]
    assert all("normalized_rows" not in s for s in detail["sources"])
    results = client.get(f"{base}/results").json()
    assert len(results) == 13
    assert sum(r["matched"] for r in results) == 6
    anomalies = client.get(f"{base}/anomalies").json()
    assert len(anomalies) == 7
    assert {a["invoice_result_id"] for a in anomalies} == {
        r["id"] for r in results if not r["matched"]
    }
    for anomaly in anomalies:
        for ref in anomaly["evidence"]:
            record = client.get(
                f"{base}/sources/{ref['document_id']}/records",
                params={"offset": ref["record_number"] - 1, "limit": 1},
            ).json()["records"][0]
            assert record["record_number"] == ref["record_number"]
            assert isinstance(record["data"]["quantity"], str)
    price = next(a for a in anomalies if a["code"] == "PRICE_MISMATCH")
    assert Decimal(price["difference"]) == Decimal("2")
    assert isinstance(price["difference"], str)


def test_identical_ordered_inputs_reuse_run(client, ids):
    original = create(client, ids)
    repeated = create(client, ids, status=200)
    assert original == repeated
    assert sum(r["id"] == original["id"] for r in client.get(URL).json()) == 1


def test_input_order_is_part_of_identity(client, ids):
    a = create(client, ids)
    b = create(client, ids[::-1])
    assert a["id"] != b["id"]


def test_filters_pagination_and_source_scope(client, ids):
    run = create(client, ids)
    base = f"{URL}/{run['id']}"
    exceptions = client.get(f"{base}/results", params={"matched": False}).json()
    assert len(exceptions) == 7
    first = client.get(f"{base}/results", params={"limit": 2}).json()
    second = client.get(f"{base}/results", params={"limit": 2, "offset": 2}).json()
    assert not ({r["id"] for r in first} & {r["id"] for r in second})
    filtered = client.get(
        f"{base}/anomalies", params={"code": "QUANTITY_MISMATCH"}
    ).json()
    assert len(filtered) == 2
    selected = client.get(
        f"{base}/anomalies",
        params={"invoice_result_id": filtered[0]["invoice_result_id"]},
    ).json()
    assert selected == [filtered[0]]
    other = upload(client, "other.csv", "INVOICE", b"sku,quantity\nA,1\n")
    assert client.get(f"{base}/sources/{other}/records").status_code == 404
    assert client.get(f"{base}/results?limit=101").status_code == 422
    assert client.get(f"{base}/anomalies?code=INVALID").status_code == 422


@pytest.mark.parametrize("path", ["", "/results", "/anomalies", "/sources/1/records"])
def test_unknown_run(client, path):
    assert client.get(f"{URL}/-1{path}").status_code == 404


@pytest.mark.parametrize("value", [[], [0], ["1"], [1, 1], list(range(1, 22))])
def test_invalid_request(client, value):
    assert client.post(URL, json={"document_ids": value}).status_code == 422


def test_missing_input(client, ids):
    before = client.get(URL).json()
    assert (
        client.post(URL, json={"document_ids": [*ids, 2147483647]}).status_code == 404
    )
    assert client.get(URL).json() == before


def test_missing_invoice_input(client, ids):
    assert client.post(URL, json={"document_ids": ids[:2]}).status_code == 422


def test_invoice_only_reports_missing_orders(client, ids):
    result = create(client, [ids[2]])
    assert result["invoice_count"] == 12
    assert result["matched_count"] == 0


def test_invalid_business_file_rejected_atomically(client, ids):
    invalid = upload(client, "bad.csv", "INVOICE", b"sku,quantity\nA,1\n")
    before = client.get(URL).json()
    response = client.post(URL, json={"document_ids": [*ids, invalid]})
    assert response.status_code == 422
    assert response.json()["detail"]["document_id"] == invalid
    assert client.get(URL).json() == before


def test_duplicate_po_identity_fails_closed(client, ids, tmp_path):
    extra = upload(
        client,
        "repeat.csv",
        "PURCHASE_ORDER",
        (tmp_path / "fixtures/purchase_orders.csv").read_bytes(),
    )
    before = client.get(URL).json()
    response = client.post(URL, json={"document_ids": [*ids, extra]})
    assert response.status_code == 422
    assert "repeated" in response.json()["detail"]
    assert client.get(URL).json() == before


def test_integrity_failure_and_historical_snapshot(client, ids, tmp_path):
    first = create(client, ids)
    original_records = client.get(
        f"{URL}/{first['id']}/sources/{ids[0]}/records"
    ).json()
    sample = (tmp_path / "fixtures/purchase_orders.csv").read_bytes()
    stored = next(p for p in (tmp_path / "store").iterdir() if p.read_bytes() == sample)
    stored.write_bytes(b"corrupted")
    assert client.post(URL, json={"document_ids": ids[::-1]}).status_code == 500
    # A completed run reads its preserved snapshot, not the modified source.
    assert client.get(f"{URL}/{first['id']}/sources/{ids[0]}/records").json() == (
        original_records
    )
    assert create(client, ids, status=200) == first


def test_database_failure_rolls_back_partial_run(client, ids, monkeypatch):
    before = client.get(URL).json()
    original = Session.add_all

    def fail_on_anomalies(self, instances):
        if instances and isinstance(instances[0], ReconciliationAnomaly):
            raise SQLAlchemyError("Injected write failure")
        return original(self, instances)

    with monkeypatch.context() as m:
        m.setattr(Session, "add_all", fail_on_anomalies)
        response = client.post(URL, json={"document_ids": ids})
        assert response.status_code == 500
    assert client.get(URL).json() == before
    # A new transaction can successfully process the same inputs.
    assert create(client, ids)["invoice_count"] == 13


def test_concurrent_identical_requests_create_one_run(tmp_path: Path, monkeypatch):
    # Dedicated committed test rows, removed explicitly even on failure.
    directory = tmp_path / "fixtures"
    generate(directory)
    storage = LocalStorage(tmp_path / "storage")
    ids = []
    try:
        with SessionLocal() as session:
            for name, kind in FILES:
                doc, _ = DocumentService(session, storage).upload(
                    name, DocumentType(kind), (directory / name).read_bytes()
                )
                ids.append(doc.id)

        barrier = Barrier(2, timeout=10)

        original = reconciliation_service.reconcile

        def synchronized_reconcile(inputs):
            # Ensure both requests saw no existing run before attempting INSERT.
            barrier.wait()
            return original(inputs)

        monkeypatch.setattr(reconciliation_service, "reconcile", synchronized_reconcile)

        def worker():
            with SessionLocal() as session:
                run, created = ReconciliationService(session, storage).create(ids)
                return run.id, created

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: worker(), range(2)))
        assert first[0] == second[0]
        assert sorted([first[1], second[1]]) == [False, True]
        with SessionLocal() as session:
            count = session.scalar(
                select(func.count())
                .select_from(ReconciliationInvoice)
                .where(ReconciliationInvoice.run_id == first[0])
            )
            assert count == 13
    finally:
        if ids:
            with SessionLocal() as session:
                run_ids = select(ReconciliationSource.run_id).where(
                    ReconciliationSource.document_id.in_(ids)
                )
                session.execute(
                    delete(ReconciliationRun).where(ReconciliationRun.id.in_(run_ids))
                )
                session.execute(delete(Document).where(Document.id.in_(ids)))
                session.commit()
