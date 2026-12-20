"""Collect reproducible synthetic business and deployed-workflow measurements."""

import argparse
import json
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from scripts.evaluate_reconciliation import INPUTS, evaluate
from scripts.generate_synthetic_data import generate
from scripts.ops_check import login, safe_url

ROOT = Path(__file__).resolve().parents[2]


def local_benchmark(directory: Path, sizes=(1, 10, 100), repetitions=3) -> list:
    scores = []
    for batches in sizes:
        target = directory / f"batch-{batches}"
        counts = generate(target, batches=batches)
        runs = [evaluate(target) for _ in range(repetitions)]
        result = dict(runs[0])
        # evaluate() times parsing and the deterministic engine, without S3,
        # database, queue or network. Use repeats, not a synthetic speed claim.
        durations = [r["parse_and_reconcile_seconds"] for r in runs]
        median = statistics.median(durations)
        result.update(
            {
                "batches": batches,
                "scenarios": counts["scenarios"],
                "repetitions": repetitions,
                "elapsed_seconds": durations,
                "median_parse_and_reconcile_seconds": median,
                "median_invoice_submissions_per_second": round(
                    result["invoice_submissions"] / median, 3
                )
                if median > 0
                else None,
                "all_repetitions_exact": all(not r["incorrect_results"] for r in runs),
            }
        )
        scores.append(result)
    return scores


def cloud_score(
    expected: list, invoices: list, anomalies: list, source_names: dict
) -> dict:
    truth = {
        (row["source"], row["supplier_code"], row["invoice_number"]): set(
            row["expected_issues"]
        )
        for row in expected
    }
    groups = {row["id"]: set() for row in invoices}
    for anomaly in anomalies:
        groups[anomaly["invoice_result_id"]].add(anomaly["code"])
    actual = {
        (
            source_names[row["source_document_id"]],
            row["supplier_code"],
            row["invoice_number"],
        ): groups[row["id"]]
        for row in invoices
    }
    if (
        len(truth) != len(expected)
        or len(actual) != len(invoices)
        or actual.keys() != truth.keys()
        or not truth
    ):
        raise RuntimeError(
            "Cloud invoice identities do not match the independent answer key"
        )
    exact = sum(actual[key] == value for key, value in truth.items())
    tp = sum(len(actual[key] & value) for key, value in truth.items())
    fp = sum(len(actual[key] - value) for key, value in truth.items())
    fn = sum(len(value - actual[key]) for key, value in truth.items())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "invoice_submissions": len(truth),
        "exact_label_accuracy": exact / len(truth),
        "anomaly_label_precision": precision,
        "anomaly_label_recall": recall,
        "anomaly_label_f1": 2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0,
        "true_positive_labels": tp,
        "false_positive_labels": fp,
        "false_negative_labels": fn,
        "matched_flags_consistent": all(
            row["matched"] == (not groups[row["id"]]) for row in invoices
        ),
    }


def request_json(client, method, path, allowed=(200,), **kwargs):
    response = client.request(method, path, **kwargs)
    if response.status_code not in allowed:
        # Never print response bodies or authorization headers.
        raise RuntimeError(
            f"{method} {path.split('?')[0]}: HTTP {response.status_code}"
        )
    return response.json(), response.status_code


def seconds_between(first, last):
    if first is None or last is None:
        return None
    return round(
        (datetime.fromisoformat(last) - datetime.fromisoformat(first)).total_seconds(),
        6,
    )


def cloud_workflow(client, directory: Path, timeout=180, poll=0.5) -> dict:
    # These are known synthetic input files. Keep the resulting run in the
    # demo workspace for review and video recording. No paid LLM calls.
    prefix = datetime.now(UTC).strftime("demo-%Y%m%d-%H%M%S")
    source_names = {}
    started = time.perf_counter()
    upload_times = []
    for filename, kind in INPUTS:
        t0 = time.perf_counter()
        with (directory / filename).open("rb") as file:
            data, _ = request_json(
                client,
                "POST",
                "/api/v1/documents",
                (201,),
                data={"document_type": kind.value},
                files={"file": (f"{prefix}-{filename}", file, "text/csv")},
            )
        source_names[data["id"]] = filename
        upload_times.append(round(time.perf_counter() - t0, 6))
        print(f"Uploaded synthetic {filename}: document {data['id']}", flush=True)
    payload = {"kind": "RECONCILE", "document_ids": list(source_names)}
    submitted = time.perf_counter()
    job, _ = request_json(client, "POST", "/api/v1/jobs", (202,), json=payload)
    job_id = job["id"]
    print(f"Submitted job {job_id}", flush=True)
    deadline = time.monotonic() + timeout
    while job["status"] not in {"SUCCEEDED", "FAILED"}:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Job not terminal after {timeout}s; inspect {job_id}")
        time.sleep(poll)
        job, _ = request_json(client, "GET", f"/api/v1/jobs/{job_id}")
    observed = time.perf_counter()
    if job["status"] != "SUCCEEDED":
        raise RuntimeError(f"Synthetic job failed: {job.get('error_code', 'UNKNOWN')}")
    run_id = job["result"]["resource_id"]
    base = f"/api/v1/reconciliations/{run_id}"
    detail, _ = request_json(client, "GET", base)
    invoices, _ = request_json(client, "GET", f"{base}/results?limit=100")
    anomalies, _ = request_json(client, "GET", f"{base}/anomalies?limit=100")
    truth = json.loads((directory / "ground_truth.json").read_text())
    score = cloud_score(truth, invoices, anomalies, source_names)
    if (
        len(invoices) != detail["invoice_count"]
        or len(anomalies) != detail["anomaly_count"]
        or sum(row["matched"] for row in invoices) != detail["matched_count"]
    ):
        raise RuntimeError("Cloud result list and persisted run counts differ")
    # Duplicate submission must reuse the durable job, not create another run.
    duplicate, status = request_json(
        client, "POST", "/api/v1/jobs", (200,), json=payload
    )
    same = (
        status == 200
        and duplicate["id"] == job_id
        and duplicate["result"]["resource_id"] == run_id
    )
    return {
        "run_id": run_id,
        "job_id": job_id,
        "synthetic_document_ids": list(source_names),
        "engine_version": detail["engine_version"],
        **score,
        "matched": detail["matched_count"],
        "exceptions": detail["exception_count"],
        "anomaly_count": detail["anomaly_count"],
        "attempts": job["total_attempts"],
        "duplicate_submission_reused_job": same,
        "upload_wall_seconds": round(submitted - started, 6),
        "individual_upload_seconds": upload_times,
        "job_client_observed_seconds": round(observed - submitted, 6),
        "upload_and_job_client_observed_seconds": round(observed - started, 6),
        "queue_wait_seconds": seconds_between(job["created_at"], job["started_at"]),
        "final_attempt_seconds": seconds_between(job["started_at"], job["finished_at"]),
        "job_end_to_end_seconds": seconds_between(
            job["created_at"], job["finished_at"]
        ),
        "poll_interval_seconds": poll,
        "note": "One observed synthetic run; polling adds delay. Not an SLA claim.",
    }


def prior_load(path: Path) -> dict:
    data = json.loads(path.read_text())
    load = data["load_test"]
    if load["requests"] != load["successes"] + load["errors"]:
        raise ValueError("Invalid load report totals")
    api = data["operations_after_load"]["api"]
    return {
        **{
            key: load[key]
            for key in (
                "observed_at",
                "requests",
                "concurrency",
                "successes",
                "errors",
                "error_rate",
                "wall_seconds",
                "requests_per_second",
                "status_counts",
                "successful_latency",
                "endpoints",
            )
        },
        "server_sample": {
            key: api[key]
            for key in (
                "sample_requests",
                "server_errors",
                "server_error_rate",
                "mean_latency_ms",
                "p95_latency_ms",
                "sample_capped",
            )
        },
    }


def results_markdown(data: dict) -> str:
    local = data["local_engine"]
    cloud = data["cloud_workflow"]
    load = data["cloud_read_load"]
    api = load["server_sample"]
    lines = [
        "# Measured Evaluation Results",
        "",
        f"Recorded: {data['recorded_at']} (UTC).",
        "",
        "## Deterministic business accuracy and local engine performance",
        "",
        "| Invoices | Accuracy | Precision | Recall | F1 | Seconds | Invoices/s |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for run in local:
        lines.append(
            f"| {run['invoice_submissions']} | {run['exact_label_accuracy']:.1%} | "
            f"{run['anomaly_label_precision']:.1%} | "
            f"{run['anomaly_label_recall']:.1%} | "
            f"{run['anomaly_label_f1']:.1%} | "
            f"{run['median_parse_and_reconcile_seconds']} | "
            f"{run['median_invoice_submissions_per_second']} |"
        )
    lines += [
        "",
        "Each size repeats the same authored cases across fictional suppliers.",
        "Three runs per size; timings include CSV parsing and reconciliation",
        "only. These are synthetic coverage checks, not real-world accuracy estimates.",
        "",
        "## Deployed asynchronous business workflow",
        "",
        f"- Run #{cloud['run_id']}: {cloud['invoice_submissions']} submissions, "
        f"{cloud['matched']} matches, {cloud['exceptions']} exceptions.",
        f"- Exact anomaly-label accuracy: {cloud['exact_label_accuracy']:.1%}.",
        "- Duplicate request reused the job: "
        f"{cloud['duplicate_submission_reused_job']}.",
        f"- Queue wait: {cloud['queue_wait_seconds']} s; final attempt: "
        f"{cloud['final_attempt_seconds']} s.",
        f"- Client-observed upload plus job completion: "
        f"{cloud['upload_and_job_client_observed_seconds']} s.",
        "",
        "The cloud run uses only the four synthetic CSV files and is retained",
        "for human review. One observed run is not an availability or throughput SLA.",
        "",
        "## Bounded public HTTPS read-load test",
        "",
        f"- {load['requests']} requests at concurrency {load['concurrency']}: "
        f"{load['successes']} successful, {load['errors']} errors.",
        f"- Client-observed P95: {load['successful_latency']['p95_ms']} ms.",
        f"- Observed request throughput: {load['requests_per_second']} requests/s.",
        f"- Server-side sampled mean/P95: {api['mean_latency_ms']} / "
        f"{api['p95_latency_ms']} ms.",
        "",
        "Client-side timing includes the network; server-side samples exclude",
        "health probes and operations snapshots. The two cohorts are not identical.",
        "The workload consists of read-only endpoints, not job submission traffic.",
        "",
        "## Limits",
        "",
        "- AI extraction, output constraints and evidence checks are covered by",
        "  test doubles and synthetic PDF fixtures. A live-model quality/cost",
        "  benchmark was not performed; cloud AI inference remains disabled.",
        "- No timed comparison with a human accounts-payable analyst was performed.",
        "  Do not infer a manual labor saving from the engine benchmark.",
        "- Synthetic lease-expiry recovery and CI deployment are documented separately",
        "  in [reliability.md](reliability.md) and [aws-cd.md](aws-cd.md).",
        "- Single-instance/Single-AZ demo; no claims of enterprise availability,",
        "  real customers or independent commercial validation.",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument(
        "--load-report", type=Path, default=ROOT / "evaluation/reliability-cloud.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "evaluation/portfolio-results.json"
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "docs/evaluation-results.md"
    )
    args = parser.parse_args()
    if args.output.exists() or args.report.exists():
        parser.error(
            "Evidence output already exists; choose distinct output/report paths"
        )
    previous = prior_load(args.load_report)
    origin = safe_url(args.url)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        local = local_benchmark(folder)
        if not all(row["all_repetitions_exact"] for row in local):
            raise SystemExit(
                "Local synthetic labels differed; inspect results before cloud writes"
            )
        print("Local reconciliation benchmarks passed.", flush=True)
        with httpx.Client(
            base_url=origin, timeout=30, trust_env=False, follow_redirects=False
        ) as client:
            login(client)
            cloud = cloud_workflow(client, folder / "batch-1")
    data = {
        "recorded_at": datetime.now(UTC).isoformat(),
        "local_engine": local,
        "cloud_workflow": cloud,
        "cloud_read_load": previous,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    args.report.write_text(results_markdown(data))
    print(results_markdown(data))
    if (
        cloud["exact_label_accuracy"] != 1
        or not cloud["matched_flags_consistent"]
        or not cloud["duplicate_submission_reused_job"]
        or previous["errors"]
    ):
        raise SystemExit("Evidence saved; inspect failed validation before publication")


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, OSError, ValueError, RuntimeError, KeyError) as exc:
        detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        raise SystemExit(f"Evaluation failed: {detail}") from None
