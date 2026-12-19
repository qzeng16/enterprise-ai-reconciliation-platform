import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from app.domain.normalization import MAX_REPORTED_ERRORS, normalize_csv
from app.parsers.csv_parser import CSVValidationError
from app.schemas.business import GoodsReceiptRow, InvoiceRow, PurchaseOrderRow
from app.schemas.document import DocumentType
from scripts.generate_synthetic_data import generate

PO = {
    "po_number": "PO-A",
    "supplier_code": "SUP-A",
    "supplier_name": "Supplier A",
    "order_date": "2026-12-01",
    "currency": "USD",
    "line_number": "1",
    "sku": "SKU-A",
    "description": "Cable",
    "quantity": "10",
    "unit_price": "8.1250",
}

INVOICE = {
    "invoice_number": "INV-A",
    "supplier_code": "SUP-A",
    "supplier_name": "Supplier A",
    "po_number": "PO-A",
    "invoice_date": "2026-12-05",
    "currency": "USD",
    "total_amount": "81.25",
    "line_number": "1",
    "po_line_number": "1",
    "sku": "SKU-A",
    "quantity": "10",
    "unit_price": "8.1250",
    "line_amount": "81.25",
}

RECEIPT = {
    "receipt_number": "GR-A",
    "po_number": "PO-A",
    "receipt_date": "2026-12-03",
    "line_number": "1",
    "po_line_number": "1",
    "sku": "SKU-A",
    "quantity": "10",
}


def as_csv(*rows: dict[str, str]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def test_normalizes_types_without_changing_business_keys():
    row = PO | {
        "po_number": " po-AbC ",
        "currency": " usd ",
        "line_number": "001",
        "quantity": " 10.1250 ",
    }
    result = normalize_csv(as_csv(row), DocumentType.PURCHASE_ORDER)
    assert result.valid and result.row_count == 1
    (record,) = result.rows
    assert record.record_number == 1
    po = record.data
    assert isinstance(po, PurchaseOrderRow)
    assert po.po_number == "po-AbC"
    assert po.currency == "USD"
    assert po.line_number == 1 and type(po.line_number) is int
    assert po.order_date == date(2026, 12, 1)
    assert isinstance(po.quantity, Decimal) and po.quantity == Decimal("10.125")
    assert isinstance(po.unit_price, Decimal) and po.unit_price == Decimal("8.125")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", "0"),
        ("quantity", "-1"),
        ("quantity", "NaN"),
        ("quantity", "Infinity"),
        ("quantity", "1e10000"),
        ("quantity", "1.23456"),
        ("quantity", "100000000000000"),
        ("quantity", "1,000"),
        ("unit_price", "-0.01"),
        ("unit_price", "0.00001"),
        ("unit_price", "$1.00"),
        ("order_date", "2026-02-30"),
        ("order_date", "20261201"),
        ("order_date", "1/12/2026"),
        ("supplier_code", " "),
        ("supplier_code", "x" * 51),
        ("sku", "x" * 101),
        ("description", "x" * 256),
        ("currency", "EUR"),
        ("line_number", "0"),
        ("line_number", "1.0"),
        ("line_number", "2147483648"),
    ],
)
def test_invalid_field_rejects_file_without_partial_records(field, value):
    bad = PO | {"line_number": "2", field: value}
    result = normalize_csv(as_csv(PO, bad), DocumentType.PURCHASE_ORDER)
    assert not result.valid and result.row_count == 2 and result.rows == ()
    assert any(
        e.code == "INVALID_FIELD" and e.field == field and e.record_number == 2
        for e in result.errors
    )


def test_precision_boundary_and_zero_unit_price():
    result = normalize_csv(
        as_csv(PO | {"quantity": "99999999999999.9999", "unit_price": "0"}),
        DocumentType.PURCHASE_ORDER,
    )
    assert result.valid
    assert result.rows[0].data.quantity == Decimal("99999999999999.9999")


@pytest.mark.parametrize(
    ("field", "value"), [("total_amount", "10.001"), ("line_amount", "-1")]
)
def test_invoice_money_limits(field, value):
    result = normalize_csv(as_csv(INVOICE | {field: value}), DocumentType.INVOICE)
    assert not result.valid and result.errors[0].field == field


def test_header_must_match_document_type():
    result = normalize_csv(as_csv(RECEIPT), DocumentType.INVOICE)
    assert result.row_count == 1 and not result.valid and not result.rows
    assert any(
        e.field == "invoice_number" and e.record_number is None for e in result.errors
    )
    assert any(e.code == "UNEXPECTED_COLUMNS" for e in result.errors)


def test_multiline_and_duplicate_line():
    second = PO | {"line_number": "2", "sku": "SKU-B"}
    good = normalize_csv(as_csv(PO, second), DocumentType.PURCHASE_ORDER)
    assert good.valid and len(good.rows) == 2
    bad = normalize_csv(
        as_csv(PO, second | {"line_number": "01"}), DocumentType.PURCHASE_ORDER
    )
    assert bad.errors[0].code == "DUPLICATE_LINE"
    assert bad.errors[0].record_number == 2 and not bad.rows


def test_conflicting_purchase_order_header():
    second = PO | {"line_number": "2", "order_date": "2026-12-02"}
    result = normalize_csv(as_csv(PO, second), DocumentType.PURCHASE_ORDER)
    assert any(
        e.code == "INCONSISTENT_HEADER" and e.field == "order_date"
        for e in result.errors
    )


def test_invoice_header_is_consistent_across_lines():
    second = INVOICE | {"line_number": "2", "total_amount": "90.00"}
    result = normalize_csv(as_csv(INVOICE, second), DocumentType.INVOICE)
    assert not result.valid
    assert any(
        e.code == "INCONSISTENT_HEADER" and e.field == "total_amount"
        for e in result.errors
    )


def test_invoice_numbers_are_supplier_scoped():
    other_supplier = INVOICE | {"supplier_code": "SUP-B", "supplier_name": "Supplier B"}
    result = normalize_csv(as_csv(INVOICE, other_supplier), DocumentType.INVOICE)
    assert result.valid and len(result.rows) == 2


def test_same_supplier_code_requires_consistent_name():
    second = PO | {"po_number": "PO-B", "supplier_name": "Supplier B"}
    result = normalize_csv(as_csv(PO, second), DocumentType.PURCHASE_ORDER)
    assert not result.valid
    assert any(e.code == "INCONSISTENT_SUPPLIER" for e in result.errors)


def test_receipt_reference_consistency():
    second = RECEIPT | {
        "line_number": "2",
        "po_line_number": "2",
        "po_number": "PO-OTHER",
    }
    result = normalize_csv(as_csv(RECEIPT, second), DocumentType.GOODS_RECEIPT)
    assert any(
        e.code == "INCONSISTENT_HEADER" and e.field == "po_number"
        for e in result.errors
    )


def test_receipt_and_invoice_allow_missing_order_reference_in_database():
    # Well-formed identifiers are valid regardless of match availability.
    receipt = normalize_csv(
        as_csv(RECEIPT | {"po_number": "PO-NOT-FOUND"}), DocumentType.GOODS_RECEIPT
    )
    assert receipt.valid and isinstance(receipt.rows[0].data, GoodsReceiptRow)
    invoice = normalize_csv(
        as_csv(INVOICE | {"po_number": "PO-NOT-FOUND", "total_amount": "200.00"}),
        DocumentType.INVOICE,
    )
    assert invoice.valid and isinstance(invoice.rows[0].data, InvoiceRow)
    assert invoice.rows[0].data.total_amount == Decimal("200.00")
    assert invoice.rows[0].data.line_amount == Decimal("81.25")


def test_error_cap_and_logical_record_numbers():
    bad = PO | {"quantity": "-1"}
    result = normalize_csv(as_csv(*([bad] * 150)), DocumentType.PURCHASE_ORDER)
    assert result.error_count == 150
    assert len(result.errors) == MAX_REPORTED_ERRORS
    assert result.errors[-1].record_number == 100
    assert not result.rows


def test_malformed_csv_is_still_a_parser_error():
    with pytest.raises(CSVValidationError):
        normalize_csv(b'po_number\n"unterminated', DocumentType.PURCHASE_ORDER)


def test_synthetic_anomalies_survive_validation(tmp_path):
    generate(tmp_path)
    records = {}
    for filename, kind, expected in (
        ("purchase_orders.csv", DocumentType.PURCHASE_ORDER, 9),
        ("goods_receipts.csv", DocumentType.GOODS_RECEIPT, 10),
        ("invoices.csv", DocumentType.INVOICE, 12),
        ("resubmissions.csv", DocumentType.INVOICE, 1),
    ):
        result = normalize_csv((tmp_path / filename).read_bytes(), kind)
        assert result.valid and result.row_count == len(result.rows) == expected
        records[filename] = [r.data for r in result.rows]
    invoices = records["invoices.csv"]
    incorrect_total = next(i for i in invoices if i.po_number == "PO-S0001-08")
    assert incorrect_total.total_amount == Decimal("101")
    assert incorrect_total.line_amount == Decimal("100")
    assert records["resubmissions.csv"][0] in invoices
