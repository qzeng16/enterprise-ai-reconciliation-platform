import hashlib

import pytest
from auth_support import authenticate_client
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.documents import get_storage
from app.core.config import PROJECT_ROOT
from app.db.session import engine, get_db
from app.integrations.storage.local import LocalStorage
from app.main import app
from app.services.document_service import MAX_FILE_SIZE

URL = "/api/v1/documents"
CSV = b"sku,quantity\nLAP-001,10\nMON-001,20\n"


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
            app.dependency_overrides, get_storage, lambda: LocalStorage(tmp_path)
        )
        try:
            with TestClient(app) as test_client:
                authenticate_client(test_client, connection, monkeypatch)
                yield test_client
        finally:
            transaction.rollback()


def upload(client, filename="orders.csv", content=CSV):
    return client.post(
        URL,
        files={"file": (filename, content, "text/csv")},
        data={"document_type": "PURCHASE_ORDER"},
    )


def test_upload_document(client, tmp_path):
    response = upload(client)
    assert response.status_code == 201
    result = response.json()
    assert result["filename"] == "orders.csv"
    assert result["row_count"] == 2
    assert result["status"] == "PARSED"
    assert result["checksum"] == hashlib.sha256(CSV).hexdigest()
    assert "storage_key" not in result
    (stored_file,) = tmp_path.iterdir()
    assert stored_file.name != "orders.csv"
    assert stored_file.read_bytes() == CSV


def test_document_query_and_preview(client):
    sample = PROJECT_ROOT / "data" / "synthetic" / "sample_purchase_orders.csv"
    response = upload(client, sample.name, sample.read_bytes())
    assert response.status_code == 201
    assert response.json()["row_count"] == 3
    doc_id = response.json()["id"]
    detail = client.get(f"{URL}/{doc_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == doc_id
    documents = client.get(URL)
    assert documents.status_code == 200
    assert any(item["id"] == doc_id for item in documents.json())
    preview = client.get(f"{URL}/{doc_id}/preview", params={"limit": 1})
    assert preview.status_code == 200
    body = preview.json()
    assert body["document_id"] == doc_id
    assert body["row_count"] == 3
    assert body["columns"][:3] == ["po_number", "supplier_code", "supplier_name"]
    assert len(body["rows"]) == 1
    assert body["rows"][0]["po_number"] == "PO-1001"
    assert body["rows"][0]["sku"] == "LAP-001"
    assert body["rows"][0]["quantity"] == "10"


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("test.exe", b"test", 415),
        ("test.pdf", b"test", 422),
        ("empty.csv", b"", 422),
        ("bad.csv", b'sku,quantity\n"missing quote,10\n', 422),
    ],
    ids=["unsupported", "invalid-pdf", "empty", "malformed"],
)
def test_rejected_file_leaves_no_data(client, tmp_path, name, content, code):
    before = client.get(URL).json()
    assert upload(client, name, content).status_code == code
    assert list(tmp_path.iterdir()) == []
    assert client.get(URL).json() == before


def test_missing_document(client):
    assert client.get(f"{URL}/-1").status_code == 404


def test_file_size_limit(client, tmp_path):
    response = upload(client, content=b"x" * (MAX_FILE_SIZE + 1))
    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_three_way_csv_uploads(client, tmp_path):
    from scripts.generate_synthetic_data import generate

    inputs = tmp_path / "fixtures"
    generate(inputs)
    for name, kind, count in (
        ("purchase_orders.csv", "PURCHASE_ORDER", 9),
        ("goods_receipts.csv", "GOODS_RECEIPT", 10),
        ("invoices.csv", "INVOICE", 12),
        ("resubmissions.csv", "INVOICE", 1),
    ):
        response = client.post(
            URL,
            files={"file": (name, (inputs / name).read_bytes(), "text/csv")},
            data={"document_type": kind},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["row_count"] == count
        assert body["document_type"] == kind
        preview = client.get(f"{URL}/{body['id']}/preview", params={"limit": 1})
        assert preview.status_code == 200
        assert preview.json()["row_count"] == count
        assert len(preview.json()["rows"]) == 1
        validation = client.get(f"{URL}/{body['id']}/validation")
        assert validation.status_code == 200
        assert validation.json()["valid"] is True
        assert validation.json()["normalized_row_count"] == count


def test_business_validation_of_uploaded_purchase_order(client):
    sample = PROJECT_ROOT / "data" / "synthetic" / "sample_purchase_orders.csv"
    response = upload(client, sample.name, sample.read_bytes())
    assert response.status_code == 201
    doc_id = response.json()["id"]
    result = client.get(f"{URL}/{doc_id}/validation")
    assert result.status_code == 200
    assert result.json() == {
        "document_id": doc_id,
        "valid": True,
        "row_count": 3,
        "normalized_row_count": 3,
        "error_count": 0,
        "errors": [],
        "errors_truncated": False,
    }
    assert client.get(f"{URL}/{doc_id}").json()["status"] == "PARSED"


def test_business_validation_preserves_invalid_upload(client):
    sample = PROJECT_ROOT / "data" / "synthetic" / "sample_purchase_orders.csv"
    invalid = sample.read_bytes().replace(b",10,800.00", b",-10,800.00")
    response = upload(client, sample.name, invalid)
    assert response.status_code == 201
    doc_id = response.json()["id"]
    result = client.get(f"{URL}/{doc_id}/validation")
    assert result.status_code == 200
    body = result.json()
    assert body["valid"] is False and body["row_count"] == 3
    assert body["normalized_row_count"] == 0 and body["error_count"] == 1
    assert body["errors"][0]["field"] == "quantity"
    assert body["errors"][0]["record_number"] == 1
    assert client.get(f"{URL}/{doc_id}/preview").json()["rows"][0]["quantity"] == "-10"
    assert client.get(f"{URL}/{doc_id}").json()["status"] == "PARSED"


def test_business_validation_missing_document(client):
    assert client.get(f"{URL}/-1/validation").status_code == 404


def test_business_validation_checks_stored_checksum(client, tmp_path):
    response = upload(client)
    assert response.status_code == 201
    doc_id = response.json()["id"]
    (stored_file,) = tmp_path.iterdir()
    stored_file.write_bytes(b"sku,quantity\nLAP-001,11\nMON-001,20\n")
    assert client.get(f"{URL}/{doc_id}/validation").status_code == 500
