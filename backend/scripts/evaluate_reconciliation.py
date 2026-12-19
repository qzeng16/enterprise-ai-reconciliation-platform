"""Measure deterministic reconciliation against independently authored labels."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from app.domain.reconciliation import ReconciliationInput, reconcile
from app.schemas.document import DocumentType
from scripts.generate_synthetic_data import OUTPUT

INPUTS = (
    ("purchase_orders.csv", DocumentType.PURCHASE_ORDER),
    ("goods_receipts.csv", DocumentType.GOODS_RECEIPT),
    ("invoices.csv", DocumentType.INVOICE),
    ("resubmissions.csv", DocumentType.INVOICE),
)


def evaluate(output: Path = OUTPUT) -> dict:
    started = perf_counter()
    documents = [
        ReconciliationInput.from_csv(name, kind, (output / name).read_bytes())
        for name, kind in INPUTS
    ]
    results = reconcile(documents)
    elapsed = perf_counter() - started
    actual = {
        (r.source, r.supplier_code, r.invoice_number): {
            issue.code.value for issue in r.anomalies
        }
        for r in results
    }
    answers = json.loads((output / "ground_truth.json").read_text(encoding="utf-8"))
    expected = {
        (r["source"], r["supplier_code"], r["invoice_number"]): set(
            r["expected_issues"]
        )
        for r in answers
    }
    if (
        len(actual) != len(results)
        or len(expected) != len(answers)
        or not expected
        or actual.keys() != expected.keys()
    ):
        raise ValueError("Evaluation requires a one-to-one match with the answer key")
    correct = tp = fp = fn = 0
    errors = []
    for key, truth in expected.items():
        predicted = actual[key]
        correct += predicted == truth
        tp += len(predicted & truth)
        fp += len(predicted - truth)
        fn += len(truth - predicted)
        if predicted != truth:
            errors.append(
                {
                    "identity": list(key),
                    "expected": sorted(truth),
                    "actual": sorted(predicted),
                }
            )
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "dataset": "synthetic_three_way_matching",
        "invoice_submissions": len(results),
        "matched": sum(r.matched for r in results),
        "exceptions": sum(not r.matched for r in results),
        "exact_label_accuracy": correct / len(expected),
        "anomaly_label_precision": precision,
        "anomaly_label_recall": recall,
        "anomaly_label_f1": (
            2 * precision * recall / (precision + recall) if precision + recall else 0.0
        ),
        "true_positive_labels": tp,
        "false_positive_labels": fp,
        "false_negative_labels": fn,
        "parse_and_reconcile_seconds": round(elapsed, 6),
        "incorrect_results": errors,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    metrics = evaluate(args.input_dir)
    print(json.dumps(metrics, indent=2))
    raise SystemExit(bool(metrics["incorrect_results"]))
