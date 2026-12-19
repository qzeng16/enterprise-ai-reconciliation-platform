import csv
import io
from decimal import Decimal

import pytest

from app.domain.reconciliation import (
    AnomalyCode,
    EvidenceRef,
    ReconciliationInput,
    ReconciliationInputError,
    reconcile,
)
from app.schemas.document import DocumentType
from scripts.evaluate_reconciliation import evaluate
from scripts.generate_synthetic_data import generate

PO = {
    "po_number": "P1",
    "supplier_code": "S1",
    "supplier_name": "Supplier",
    "order_date": "2026-01-01",
    "currency": "USD",
    "line_number": 1,
    "sku": "SKU1",
    "description": "Item",
    "quantity": "10",
    "unit_price": "10.00",
}
GR = {
    "receipt_number": "R1",
    "po_number": "P1",
    "receipt_date": "2026-01-02",
    "line_number": 1,
    "po_line_number": 1,
    "sku": "SKU1",
    "quantity": "10",
}
INV = {
    "invoice_number": "I1",
    "supplier_code": "S1",
    "supplier_name": "Supplier",
    "po_number": "P1",
    "invoice_date": "2026-01-03",
    "currency": "USD",
    "total_amount": "100.00",
    "line_number": 1,
    "po_line_number": 1,
    "sku": "SKU1",
    "quantity": "10",
    "unit_price": "10.00",
    "line_amount": "100.00",
}


def document(kind, source, *rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return ReconciliationInput.from_csv(source, kind, stream.getvalue().encode())


def po(*rows, source="po"):
    return document(DocumentType.PURCHASE_ORDER, source, *(rows or (PO,)))


def gr(*rows, source="gr"):
    return document(DocumentType.GOODS_RECEIPT, source, *(rows or (GR,)))


def inv(*rows, source="inv"):
    return document(DocumentType.INVOICE, source, *(rows or (INV,)))


def codes(result):
    return {a.code for a in result.anomalies}


def test_synthetic_evaluation(tmp_path):
    generate(tmp_path)
    metrics = evaluate(tmp_path)
    assert metrics["invoice_submissions"] == 13
    assert metrics["matched"] == 6
    assert metrics["exceptions"] == 7
    assert metrics["exact_label_accuracy"] == 1.0
    assert metrics["anomaly_label_f1"] == 1.0
    assert metrics["true_positive_labels"] == 7


def test_synthetic_larger_dataset(tmp_path):
    generate(tmp_path, batches=20)
    metrics = evaluate(tmp_path)
    assert metrics["invoice_submissions"] == 260
    assert metrics["incorrect_results"] == []


def test_matching_invoice():
    (result,) = reconcile([po(), gr(), inv()])
    assert result.matched
    assert result.supplier_code == "S1"
    assert result.source == "inv"


def test_partial_delivery_is_valid():
    (result,) = reconcile(
        [
            po(),
            gr({**GR, "quantity": "6"}),
            inv({**INV, "quantity": "6", "line_amount": "60", "total_amount": "60"}),
        ]
    )
    assert result.matched


def test_quantity_uses_order_cap_even_with_excess_receipts():
    (result,) = reconcile(
        [
            po(),
            gr({**GR, "quantity": "12"}),
            inv({**INV, "quantity": "11", "line_amount": "110", "total_amount": "110"}),
        ]
    )
    (issue,) = result.anomalies
    assert issue.code == AnomalyCode.QUANTITY_MISMATCH
    assert issue.expected == Decimal("10")
    assert issue.actual == Decimal("11")
    assert issue.difference == Decimal("1")
    assert EvidenceRef("gr", 1) in issue.evidence


def test_future_receipt_does_not_authorize_invoice():
    (result,) = reconcile([po(), gr({**GR, "receipt_date": "2026-01-04"}), inv()])
    assert codes(result) == {AnomalyCode.MISSING_RECEIPT}


def test_cumulative_quantity_and_date_order():
    early = {
        **INV,
        "invoice_date": "2026-01-03",
        "quantity": "6",
        "line_amount": "60",
        "total_amount": "60",
    }
    late = {
        **INV,
        "invoice_number": "I2",
        "invoice_date": "2026-01-04",
        "quantity": "5",
        "line_amount": "50",
        "total_amount": "50",
    }
    late_result, early_result = reconcile([po(), gr(), inv(late, early)])
    assert early_result.matched
    (issue,) = late_result.anomalies
    assert issue.code == AnomalyCode.QUANTITY_MISMATCH
    assert issue.actual == 11
    assert issue.expected == 10
    assert EvidenceRef("inv", 2) in issue.evidence


def test_duplicate_does_not_consume_quantity():
    half = {**INV, "quantity": "5", "line_amount": "50", "total_amount": "50"}
    different = {**half, "invoice_number": "I2"}
    original, duplicate, second = reconcile(
        [
            po(),
            gr(),
            inv(half),
            inv(half, source="duplicate"),
            inv(different, source="next"),
        ]
    )
    assert original.matched and second.matched
    assert codes(duplicate) == {AnomalyCode.DUPLICATE_INVOICE}
    assert duplicate.anomalies[0].evidence == (
        EvidenceRef("inv", 1),
        EvidenceRef("duplicate", 1),
    )


def test_duplicate_is_supplier_scoped():
    first, second = reconcile(
        [po(), gr(), inv(), inv({**INV, "supplier_code": "S2"}, source="other")]
    )
    assert first.matched
    assert codes(second) == {AnomalyCode.SUPPLIER_MISMATCH}


@pytest.mark.parametrize("change", [{"sku": "other"}, {"po_line_number": 2}])
def test_unexpected_item(change):
    (result,) = reconcile([po(), gr(), inv({**INV, **change})])
    assert codes(result) == {AnomalyCode.UNEXPECTED_ITEM}


def test_wrong_sku_receipts_do_not_authorize_invoice():
    (result,) = reconcile([po(), gr({**GR, "sku": "other"}), inv()])
    assert codes(result) == {AnomalyCode.MISSING_RECEIPT}


def test_missing_order_does_not_invent_dependent_findings():
    (result,) = reconcile([gr(), inv()])
    assert codes(result) == {AnomalyCode.MISSING_PO}


def test_price_mismatch_even_when_receipt_missing():
    (result,) = reconcile(
        [
            po(),
            inv(
                {**INV, "unit_price": "11", "line_amount": "110", "total_amount": "110"}
            ),
        ]
    )
    assert codes(result) == {AnomalyCode.PRICE_MISMATCH, AnomalyCode.MISSING_RECEIPT}


def test_amount_checks_are_independent():
    (result,) = reconcile(
        [po(), gr(), inv({**INV, "line_amount": "101", "total_amount": "102"})]
    )
    assert {a.field for a in result.anomalies} == {"total_amount", "line_amount"}
    assert codes(result) == {AnomalyCode.AMOUNT_MISMATCH}
    assert all(a.difference == 1 for a in result.anomalies)


def test_multiline_invoice_total_and_duplicate():
    first = {**INV, "quantity": "5", "line_amount": "50"}
    second = {**first, "line_number": 2}
    original, duplicate = reconcile(
        [po(), gr(), inv(first, second), inv(first, second, source="duplicate")]
    )
    assert original.matched
    assert codes(duplicate) == {AnomalyCode.DUPLICATE_INVOICE}


def test_round_half_up():
    (result,) = reconcile(
        [
            po({**PO, "unit_price": "0.005"}),
            gr(),
            inv(
                {
                    **INV,
                    "unit_price": "0.005",
                    "quantity": "1",
                    "line_amount": "0.01",
                    "total_amount": "0.01",
                }
            ),
        ]
    )
    assert result.matched


@pytest.mark.parametrize("make", [po, gr])
def test_repeated_master_identity_fails_closed(make):
    with pytest.raises(ReconciliationInputError, match="repeated"):
        reconcile([make(), make(source="other")])


def test_duplicate_source_key_rejected():
    with pytest.raises(ReconciliationInputError, match="unique"):
        reconcile([po(), gr(source="po")])


def test_invalid_normalized_data_cannot_enter_engine():
    with pytest.raises(ReconciliationInputError, match="invalid"):
        inv({**INV, "quantity": "-1"})


def test_equal_date_ties_follow_submission_order():
    first = {**INV, "quantity": "6", "line_amount": "60", "total_amount": "60"}
    second = {**first, "invoice_number": "I2"}
    a, b = reconcile([po(), gr(), inv(first), inv(second, source="next")])
    assert a.matched
    assert codes(b) == {AnomalyCode.QUANTITY_MISMATCH}


def test_receipt_evidence_is_bounded_and_counted():
    rows = [{**GR, "receipt_number": f"R{i}", "quantity": "0.1"} for i in range(30)]
    (result,) = reconcile([po(), gr(*rows), inv()])
    (issue,) = result.anomalies
    assert issue.expected == Decimal("3")
    assert len(issue.evidence) == 22
    assert issue.evidence_count == 32
