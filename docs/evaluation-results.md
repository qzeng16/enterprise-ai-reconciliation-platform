# Measured Evaluation Results

Recorded: 2026-12-20T06:02:30.114165+00:00 (UTC).

## Deterministic business accuracy and local engine performance

| Invoices | Accuracy | Precision | Recall | F1 | Seconds | Invoices/s |
|---:|---:|---:|---:|---:|---:|---:|
| 13 | 100.0% | 100.0% | 100.0% | 100.0% | 0.002853 | 4556.607 |
| 130 | 100.0% | 100.0% | 100.0% | 100.0% | 0.012101 | 10742.914 |
| 1300 | 100.0% | 100.0% | 100.0% | 100.0% | 0.125921 | 10323.933 |

Each size repeats the same authored cases across fictional suppliers.
Three runs per size; timings include CSV parsing and reconciliation
only. These are synthetic coverage checks, not real-world accuracy estimates.

## Deployed asynchronous business workflow

- Run #4: 13 submissions, 6 matches, 7 exceptions.
- Exact anomaly-label accuracy: 100.0%.
- Duplicate request reused the job: True.
- Queue wait: 0.170954 s; final attempt: 0.673397 s.
- Client-observed upload plus job completion: 2.112769 s.

The cloud run uses only the four synthetic CSV files and is retained
for human review. One observed run is not an availability or throughput SLA.

## Bounded public HTTPS read-load test

- 90 requests at concurrency 4: 90 successful, 0 errors.
- Client-observed P95: 65.93 ms.
- Observed request throughput: 82.748 requests/s.
- Server-side sampled mean/P95: 11.169 / 30.782 ms.

Client-side timing includes the network; server-side samples exclude
health probes and operations snapshots. The two cohorts are not identical.
The workload consists of read-only endpoints, not job submission traffic.

## Limits

- AI extraction, output constraints and evidence checks are covered by
  test doubles and synthetic PDF fixtures. A live-model quality/cost
  benchmark was not performed; cloud AI inference remains disabled.
- No timed comparison with a human accounts-payable analyst was performed.
  Do not infer a manual labor saving from the engine benchmark.
- Synthetic lease-expiry recovery and CI deployment are documented separately
  in [reliability.md](reliability.md) and [aws-cd.md](aws-cd.md).
- Single-instance/Single-AZ demo; no claims of enterprise availability,
  real customers or independent commercial validation.
