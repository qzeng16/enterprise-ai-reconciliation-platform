"""Generate reproducible three-way matching fixtures, with separate answer keys."""

import argparse
import csv
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[2] / "data/synthetic/three_way"
MAX_BATCHES = 10_000 // 12  # 12 primary invoice lines per batch.


@dataclass(frozen=True)
class Case:
    name: str
    receipts: tuple[int, ...] = (10,)
    bills: tuple[int, ...] = (10,)
    price: str = "10.00"
    declared_total: str | None = None
    has_order: bool = True
    duplicate: bool = False
    last_bill_issue: str | None = None


# Labels are authored independently of the reconciliation engine.
CASES = (
    Case("matched"),
    Case("partial_receipt_and_invoice", receipts=(6,), bills=(6,)),
    Case("split_delivery", receipts=(4, 6), bills=(4, 6)),
    Case("short_delivery", receipts=(8,), last_bill_issue="QUANTITY_MISMATCH"),
    Case("price_increase", price="12.00", last_bill_issue="PRICE_MISMATCH"),
    Case("unknown_order", has_order=False, last_bill_issue="MISSING_PO"),
    Case("no_receipt", receipts=(), last_bill_issue="MISSING_RECEIPT"),
    Case("incorrect_total", declared_total="101.00", last_bill_issue="AMOUNT_MISMATCH"),
    Case("resubmitted_invoice", duplicate=True),
    Case("cumulative_overbilling", bills=(6, 5), last_bill_issue="QUANTITY_MISMATCH"),
)


def generate(output: Path = OUTPUT, batches: int = 1) -> dict[str, int]:
    if not 1 <= batches <= MAX_BATCHES:
        raise ValueError(f"batches must be between 1 and {MAX_BATCHES}")

    orders, receipts, invoices, duplicates, answers = [], [], [], [], []
    for batch in range(1, batches + 1):
        supplier = {
            "supplier_code": f"SYN-{batch:04d}",
            "supplier_name": f"Synthetic Supplier {batch:04d}",
        }
        for index, case in enumerate(CASES, 1):
            key = f"S{batch:04d}-{index:02d}"
            po = f"PO-{key}"
            item = {"po_line_number": 1, "sku": "CABLE-01"}
            if case.has_order:
                orders.append(
                    {
                        "po_number": po,
                        **supplier,
                        "order_date": "2026-12-01",
                        "currency": "USD",
                        "line_number": 1,
                        "sku": item["sku"],
                        "description": "USB cable",
                        "quantity": 10,
                        "unit_price": "10.00",
                    }
                )
            for n, qty in enumerate(case.receipts, 1):
                receipts.append(
                    {
                        "receipt_number": f"GR-{key}-{n}",
                        "po_number": po,
                        "receipt_date": f"2026-12-{n + 1:02d}",
                        "line_number": 1,
                        **item,
                        "quantity": qty,
                    }
                )
            for n, qty in enumerate(case.bills, 1):
                number = f"INV-{key}-{n}"
                amount = format(qty * Decimal(case.price), ".2f")
                row = {
                    "invoice_number": number,
                    **supplier,
                    "po_number": po,
                    "invoice_date": f"2026-12-{n + 4:02d}",
                    "currency": "USD",
                    "total_amount": case.declared_total or amount,
                    "line_number": 1,
                    **item,
                    "quantity": qty,
                    "unit_price": case.price,
                    "line_amount": amount,
                }
                invoices.append(row)
                issue = case.last_bill_issue if n == len(case.bills) else None
                answer = {
                    "scenario": case.name,
                    "source": "invoices.csv",
                    "supplier_code": supplier["supplier_code"],
                    "invoice_number": number,
                    "po_number": po,
                    "expected_issues": [issue] if issue else [],
                }
                answers.append(answer)
                if case.duplicate:
                    # Re-submit the business key in a separate source document.
                    duplicates.append(row.copy())
                    answers.append(
                        {
                            **answer,
                            "source": "resubmissions.csv",
                            "expected_issues": ["DUPLICATE_INVOICE"],
                        }
                    )

    files = {
        "purchase_orders.csv": orders,
        "goods_receipts.csv": receipts,
        "invoices.csv": invoices,
        "resubmissions.csv": duplicates,
    }
    output.mkdir(parents=True, exist_ok=True)
    for filename, rows in files.items():
        with (output / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(
                stream, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
    (output / "ground_truth.json").write_text(
        json.dumps(answers, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "scenarios": len(CASES) * batches,
        "orders": len(orders),
        "receipts": len(receipts),
        "invoices": len(invoices),
        "resubmissions": len(duplicates),
        "submissions": len(answers),
        "expected_exceptions": sum(bool(row["expected_issues"]) for row in answers),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batches", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.batches <= MAX_BATCHES:
        parser.error(f"--batches must be between 1 and {MAX_BATCHES}")
    print(json.dumps(generate(batches=args.batches), indent=2))
    print(f"Output: {OUTPUT}")
