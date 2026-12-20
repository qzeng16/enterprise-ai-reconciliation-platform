import pytest

from scripts.evaluate_portfolio import cloud_score, local_benchmark, seconds_between


def examples():
    truth = [
        {
            "source": "invoices.csv",
            "supplier_code": "S1",
            "invoice_number": "I1",
            "expected_issues": [],
        },
        {
            "source": "resubmissions.csv",
            "supplier_code": "S1",
            "invoice_number": "I1",
            "expected_issues": ["DUPLICATE_INVOICE"],
        },
    ]
    invoices = [
        {
            "id": 1,
            "source_document_id": 10,
            "supplier_code": "S1",
            "invoice_number": "I1",
            "matched": True,
        },
        {
            "id": 2,
            "source_document_id": 11,
            "supplier_code": "S1",
            "invoice_number": "I1",
            "matched": False,
        },
    ]
    anomalies = [{"invoice_result_id": 2, "code": "DUPLICATE_INVOICE"}]
    return truth, invoices, anomalies, {10: "invoices.csv", 11: "resubmissions.csv"}


def test_score_duplicate_identity_and_incorrect_label():
    truth, invoices, issues, names = examples()
    correct = cloud_score(truth, invoices, issues, names)
    assert correct["exact_label_accuracy"] == 1
    assert correct["anomaly_label_f1"] == 1
    incorrect = cloud_score(truth, invoices, [], names)
    assert incorrect["exact_label_accuracy"] == 0.5
    assert incorrect["false_negative_labels"] == 1
    assert incorrect["matched_flags_consistent"] is False
    with pytest.raises(RuntimeError):
        cloud_score(truth, invoices[:1], [], names)


def test_local_benchmark_repeated_synthetic_cases(tmp_path):
    rows = local_benchmark(tmp_path, sizes=(1, 2), repetitions=2)
    assert [row["invoice_submissions"] for row in rows] == [13, 26]
    assert all(row["all_repetitions_exact"] for row in rows)
    assert all(len(row["elapsed_seconds"]) == 2 for row in rows)


def test_timestamp_durations():
    assert (
        seconds_between("2026-12-20T00:00:00+00:00", "2026-12-20T00:00:02.5+00:00")
        == 2.5
    )
    assert seconds_between(None, None) is None
