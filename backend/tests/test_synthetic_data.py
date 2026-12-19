import json
from collections import Counter
from decimal import Decimal

import pytest

from app.parsers.csv_parser import parse_csv
from scripts.generate_synthetic_data import MAX_BATCHES, generate


def test_reproducible_and_parseable(tmp_path):
    summary = generate(tmp_path)
    assert summary == {
        "scenarios": 10,
        "orders": 9,
        "receipts": 10,
        "invoices": 12,
        "resubmissions": 1,
        "submissions": 13,
        "expected_exceptions": 7,
    }
    snapshot = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    generate(tmp_path)
    assert snapshot == {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    for name, data in snapshot.items():
        if name.endswith(".csv"):
            rows = parse_csv(data)
            assert all(
                "scenario" not in row and "expected_issues" not in row for row in rows
            )


def test_expected_labels_and_source_keys(tmp_path):
    generate(tmp_path, batches=2)
    answers = json.loads((tmp_path / "ground_truth.json").read_text())
    labels = Counter(issue for a in answers for issue in a["expected_issues"])
    assert labels == {
        "QUANTITY_MISMATCH": 4,
        "PRICE_MISMATCH": 2,
        "MISSING_PO": 2,
        "MISSING_RECEIPT": 2,
        "AMOUNT_MISMATCH": 2,
        "DUPLICATE_INVOICE": 2,
    }

    def key(source, row):
        return source, row["supplier_code"], row["invoice_number"]

    expected = {key(row["source"], row) for row in answers}
    actual = {
        key(source, row)
        for source in ("invoices.csv", "resubmissions.csv")
        for row in parse_csv((tmp_path / source).read_bytes())
    }
    assert actual == expected
    assert len(actual) == len(answers) == 26


def test_partial_split_and_cumulative_billing(tmp_path):
    generate(tmp_path)
    bills = parse_csv((tmp_path / "invoices.csv").read_bytes())
    receipts = parse_csv((tmp_path / "goods_receipts.csv").read_bytes())

    def quantities(rows, po):
        return [int(row["quantity"]) for row in rows if row["po_number"] == po]

    assert (
        quantities(receipts, "PO-S0001-02") == quantities(bills, "PO-S0001-02") == [6]
    )
    assert quantities(receipts, "PO-S0001-03") == [4, 6]
    assert quantities(bills, "PO-S0001-03") == [4, 6]
    assert quantities(receipts, "PO-S0001-10") == [10]
    assert quantities(bills, "PO-S0001-10") == [6, 5]
    answers = json.loads((tmp_path / "ground_truth.json").read_text())
    assert [
        a["expected_issues"] for a in answers if a["po_number"] == "PO-S0001-10"
    ] == [[], ["QUANTITY_MISMATCH"]]


def test_missing_inputs_amounts_and_resubmission(tmp_path):
    generate(tmp_path)

    def load(filename):
        return parse_csv((tmp_path / filename).read_bytes())

    orders = load("purchase_orders.csv")
    receipts = load("goods_receipts.csv")
    invoices = load("invoices.csv")
    assert {i["po_number"] for i in invoices} - {p["po_number"] for p in orders} == {
        "PO-S0001-06"
    }
    assert {i["po_number"] for i in invoices} - {r["po_number"] for r in receipts} == {
        "PO-S0001-07"
    }
    assert load("resubmissions.csv") == [
        i for i in invoices if i["po_number"] == "PO-S0001-09"
    ]
    for row in invoices:
        amount = Decimal(row["unit_price"]) * Decimal(row["quantity"])
        assert Decimal(row["line_amount"]) == amount
        difference = Decimal(row["total_amount"]) - amount
        assert difference == (1 if row["po_number"] == "PO-S0001-08" else 0)
        assert row["unit_price"] == (
            "12.00" if row["po_number"] == "PO-S0001-05" else "10.00"
        )


def test_reject_invalid_batch_count_before_writing(tmp_path):
    for invalid in (0, MAX_BATCHES + 1):
        with pytest.raises(ValueError):
            generate(tmp_path, invalid)
    assert not list(tmp_path.iterdir())
