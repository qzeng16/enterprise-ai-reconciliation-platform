"""Bounded per-process API telemetry and allowlisted structured events."""

import json
import logging
import math
import time
from collections import deque
from datetime import UTC, datetime
from threading import Lock
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("ledgerworks.events")
# Dedicated JSON stream: no request body, query string, token, or exception text.
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False

_FIELDS = {
    "request_id",
    "method",
    "route",
    "status",
    "duration_ms",
    "job_id",
    "kind",
    "attempt",
    "finalized",
    "error_code",
    "retryable",
    "sent",
    "failed",
    "error_type",
    "model",
    "input_tokens",
    "output_tokens",
}


def event(name: str, **fields: object) -> None:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": name,
        **{key: value for key, value in fields.items() if key in _FIELDS},
    }
    logger.info(json.dumps(record, separators=(",", ":")))


class RequestMetrics:
    """At most 8192 recent observations; no unbounded per-URL labels."""

    def __init__(self, capacity: int = 8192, window: float = 300.0):
        self.capacity = capacity
        self.window = window
        self.records = deque(maxlen=capacity)
        self.lock = Lock()
        self.total = 0
        self.dropped_at = -math.inf

    def record(self, status: int, latency_ms: float, now: float | None = None):
        with self.lock:
            now = time.monotonic() if now is None else now
            self._expire(now)
            if len(self.records) == self.capacity:
                self.dropped_at = self.records[0][0]
            self.records.append((now, status, round(max(0, latency_ms), 3)))
            self.total += 1

    def _expire(self, now: float):
        while self.records and self.records[0][0] <= now - self.window:
            self.records.popleft()

    def snapshot(self, now: float | None = None) -> dict:
        with self.lock:
            now = time.monotonic() if now is None else now
            self._expire(now)
            records = tuple(self.records)
            total = self.total
            capped = self.dropped_at > now - self.window
        latencies = sorted(item[2] for item in records)
        count = len(records)
        failures = sum(item[1] >= 500 for item in records)
        return {
            "scope": "single_api_process",
            "window_seconds": self.window,
            "sample_capped": capped,
            "requests_since_start": total,
            "sample_requests": count,
            "server_errors": failures,
            "client_errors": sum(400 <= item[1] < 500 for item in records),
            "server_error_rate": round(failures / count, 5) if count else None,
            "mean_latency_ms": round(sum(latencies) / count, 3) if count else None,
            "p95_latency_ms": latencies[math.ceil(count * 0.95) - 1] if count else None,
        }


request_metrics = RequestMetrics()


class RequestTelemetryMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Issue our own correlation ID rather than logging attacker input.
        request_id = uuid4().hex
        started = time.perf_counter()
        status = 500

        async def with_request_id(message: Message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {
                    **message,
                    "headers": [
                        (key, value)
                        for key, value in message.get("headers", [])
                        if key.lower() != b"x-request-id"
                    ]
                    + [(b"x-request-id", request_id.encode("ascii"))],
                }
            await send(message)

        try:
            await self.app(scope, receive, with_request_id)
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            route = getattr(scope.get("route"), "path", "[unmatched]")
            method = scope["method"]
            if method not in {
                "GET",
                "POST",
                "PATCH",
                "PUT",
                "DELETE",
                "HEAD",
                "OPTIONS",
            }:
                method = "OTHER"
            # Probe traffic is omitted from business API latency/error metrics.
            if not route.startswith("/health/") and route not in {
                "/ops/metrics",
                "/api/v1/ops/metrics",
            }:
                request_metrics.record(status, elapsed)
                event(
                    "http_request",
                    request_id=request_id,
                    method=method,
                    route=route,
                    status=status,
                    duration_ms=round(elapsed, 3),
                )
