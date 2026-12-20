"""Monitor LedgerWorks and optionally run a bounded read-only load test."""

import argparse
import getpass
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

PATHS = ("/api/v1/info", "/health/ready", "/api/v1/documents?limit=1")


def safe_url(value: str) -> str:
    url = urlsplit(value)
    local = url.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        url.scheme not in ({"https", "http"} if local else {"https"})
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in {"", "/"}
    ):
        raise ValueError("Use an HTTPS application origin or a local HTTP origin")
    return value.rstrip("/")


def login(client: httpx.Client) -> None:
    email = input("Administrator email: ").strip()
    password = getpass.getpass("Password: ")
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    if res.status_code != 200:
        raise RuntimeError(f"Login failed (HTTP {res.status_code})")
    client.headers["Authorization"] = f"Bearer {res.json()['access_token']}"


def checked_get(client: httpx.Client, path: str):
    res = client.get(path)
    if res.status_code != 200:
        raise RuntimeError(f"Check failed: {path} HTTP {res.status_code}")
    return res.json()


def snapshot(client: httpx.Client) -> dict:
    readiness = checked_get(client, "/health/ready")
    if readiness.get("status") != "ready":
        raise RuntimeError("Readiness check failed")
    return checked_get(client, "/api/v1/ops/metrics")


def latency_summary(values: list[float]) -> dict:
    if not values:
        return {"mean_ms": None, "p50_ms": None, "p95_ms": None, "max_ms": None}
    ordered = sorted(values)
    return {
        "mean_ms": round(sum(ordered) / len(ordered), 3),
        "p50_ms": round(ordered[math.ceil(len(ordered) * 0.50) - 1], 3),
        "p95_ms": round(ordered[math.ceil(len(ordered) * 0.95) - 1], 3),
        "max_ms": round(ordered[-1], 3),
    }


def load_test(client: httpx.Client, requests: int, concurrency: int) -> dict:
    if not 3 <= requests <= 300 or not 1 <= concurrency <= 8:
        raise ValueError("Read test is limited to 3-300 requests and 1-8 clients")

    def one(i):
        path = PATHS[i % len(PATHS)]
        start = time.perf_counter()
        outcome = "transport_error"
        try:
            response = client.get(path)
            outcome = str(response.status_code)
        except httpx.RequestError:
            pass
        return path.split("?")[0], outcome, (time.perf_counter() - start) * 1000

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        rows = list(pool.map(one, range(requests)))
    elapsed = time.perf_counter() - began
    paths = {}
    for path in sorted({row[0] for row in rows}):
        items = [row for row in rows if row[0] == path]
        ok = [ms for _, status, ms in items if status == "200"]
        paths[path] = {
            "requests": len(items),
            "successes": len(ok),
            "errors": len(items) - len(ok),
            **latency_summary(ok),
        }
    statuses = {}
    for _, status, _ in rows:
        statuses[status] = statuses.get(status, 0) + 1
    successes = statuses.get("200", 0)
    return {
        "observed_at": datetime.now(UTC).isoformat(),
        "requests": requests,
        "concurrency": concurrency,
        "successes": successes,
        "errors": requests - successes,
        "error_rate": round((requests - successes) / requests, 5),
        "wall_seconds": round(elapsed, 3),
        "requests_per_second": round(requests / elapsed, 3),
        "status_counts": statuses,
        "successful_latency": latency_summary(
            [ms for _, status, ms in rows if status == "200"]
        ),
        "endpoints": paths,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--watch", type=int, metavar="SECONDS")
    modes.add_argument("--load", action="store_true")
    parser.add_argument("--requests", type=int, default=90)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.watch is not None and args.watch < 15:
        parser.error("--watch interval must be at least 15 seconds")
    if args.watch is not None and args.output:
        parser.error("--output is supported for one-shot checks only")
    try:
        with httpx.Client(
            base_url=safe_url(args.url),
            timeout=15.0,
            follow_redirects=False,
            trust_env=False,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=8),
        ) as client:
            login(client)
            while True:
                data = {"operations": snapshot(client)}
                if args.load:
                    data["load_test"] = load_test(
                        client, args.requests, args.concurrency
                    )
                    data["operations_after_load"] = snapshot(client)
                print(json.dumps(data, indent=2), flush=True)
                if args.output:
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    with args.output.open("x", encoding="utf-8") as output:
                        json.dump(data, output, indent=2)
                        output.write("\n")
                current = data.get("operations_after_load", data["operations"])
                unhealthy = bool(current["alerts"]) or bool(
                    data.get("load_test", {}).get("errors")
                )
                if unhealthy:
                    print("ALERT: review the snapshot", file=sys.stderr, flush=True)
                if not args.watch:
                    return 2 if unhealthy else 0
                time.sleep(args.watch)
    except KeyboardInterrupt:
        return 0
    except (httpx.HTTPError, OSError, ValueError, RuntimeError, KeyError) as exc:
        # Never print authorization headers, response bodies or provider errors.
        # RuntimeError messages above contain only controlled status information.
        detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print(f"CHECK FAILED: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
