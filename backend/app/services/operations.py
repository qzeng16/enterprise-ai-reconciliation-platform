"""Read-only operations snapshot; durable work state comes from PostgreSQL."""

import json
import os
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy import BigInteger, cast, func, select, union_all
from sqlalchemy.orm import Session

from app.core.observability import request_metrics
from app.core.queue_config import queue_settings
from app.models.ai import AnomalyExplanation, DocumentExtraction
from app.models.job import ProcessingJob
from app.schemas.job import JobStatus
from app.services.job_service import db_now


def job_metrics(db: Session, now) -> dict:
    job = ProcessingJob
    counts = dict(
        db.execute(select(job.status, func.count()).group_by(job.status)).all()
    )
    states = {state.value: counts.get(state.value, 0) for state in JobStatus}
    waiting = job.status.in_([JobStatus.PENDING, JobStatus.RETRY_WAIT])
    due = waiting & (job.available_at <= now)
    ready_count, oldest = db.execute(
        select(func.count(), func.min(job.available_at)).where(due)
    ).one()
    expired = db.scalar(
        select(func.count()).where(
            job.status == JobStatus.RUNNING, job.lease_until <= now
        )
    )
    window = now - timedelta(hours=24)
    completed = job.status.in_([JobStatus.SUCCEEDED, JobStatus.FAILED])
    total, failed, attempt_time, end_to_end = db.execute(
        select(
            func.count(),
            func.count().filter(job.status == JobStatus.FAILED),
            func.avg(func.extract("epoch", job.finished_at - job.started_at)),
            func.avg(func.extract("epoch", job.finished_at - job.created_at)),
        ).where(completed, job.finished_at >= window)
    ).one()
    return {
        "states": states,
        "due_jobs": ready_count,
        "oldest_due_seconds": round(max(0, (now - oldest).total_seconds()), 3)
        if oldest
        else None,
        "expired_leases": expired,
        "terminal_window_hours": 24,
        "terminal_jobs": total,
        "failed_jobs": failed,
        "failure_rate": round(failed / total, 5) if total else None,
        "mean_final_attempt_seconds": round(float(attempt_time), 3)
        if attempt_time is not None
        else None,
        "mean_end_to_end_seconds": round(float(end_to_end), 3)
        if end_to_end is not None
        else None,
    }


def redis_metrics() -> dict:
    try:
        with Redis.from_url(
            queue_settings.redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
            retry=Retry(NoBackoff(), 0),
        ) as client:
            client.ping()
            # No KEYS/SCAN in the request path. Default Celery priority only.
            depth = client.llen(queue_settings.queue_name)
            return {"status": "connected", "default_priority_queue_depth": depth}
    except RedisError:
        return {"status": "unavailable", "default_priority_queue_depth": None}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> str | None:
    """Optional operator-supplied rates; not a provider invoice or live quote."""
    try:
        rates = json.loads(os.getenv("AI_COST_RATES_JSON", "{}"))
        rate = rates[model]
        input_rate = Decimal(str(rate["input_per_million_usd"]))
        output_rate = Decimal(str(rate["output_per_million_usd"]))
        if not all(
            v.is_finite() and 0 <= v <= 10000 for v in (input_rate, output_rate)
        ):
            return None
        cost = (input_rate * input_tokens + output_rate * output_tokens) / 1_000_000
        return str(cost.quantize(Decimal("0.000001")))
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None


def ai_metrics(db: Session, now) -> dict:
    since = now - timedelta(hours=24)
    usage = union_all(
        *[
            select(model.usage.label("usage")).where(model.created_at >= since)
            for model in (DocumentExtraction, AnomalyExplanation)
        ]
    ).subquery()
    fields = usage.c.usage
    model = fields["model"].astext
    rows = db.execute(
        select(
            model.label("model"),
            func.count(),
            func.sum(cast(fields["input_tokens"].astext, BigInteger)),
            func.sum(cast(fields["output_tokens"].astext, BigInteger)),
            func.avg(cast(fields["latency_ms"].astext, BigInteger)),
        ).group_by(model)
    ).all()
    result = []
    for name, count, inputs, outputs, latency in rows:
        result.append(
            {
                "model": name,
                "stored_artifacts": count,
                "input_tokens": int(inputs or 0),
                "output_tokens": int(outputs or 0),
                "mean_latency_ms": round(float(latency), 3)
                if latency is not None
                else None,
                "estimated_cost_usd": estimate_cost(
                    name, int(inputs or 0), int(outputs or 0)
                ),
            }
        )
    return {
        "window_hours": 24,
        "coverage": "persisted_ai_artifacts_only",
        "models": sorted(result, key=lambda row: row["model"] or ""),
    }


def alerts(api: dict, jobs: dict, broker: dict) -> list[dict]:
    flags = []

    def add(code: str, threshold: str):
        flags.append({"code": code, "threshold": threshold})

    if broker["status"] != "connected":
        add("REDIS_UNAVAILABLE", "ping failed")
    if jobs["expired_leases"]:
        add("EXPIRED_JOB_LEASE", "> 0")
    if jobs["due_jobs"] >= 20:
        add("JOB_BACKLOG", ">= 20 due jobs")
    if (jobs["oldest_due_seconds"] or 0) >= 120:
        add("STALE_JOB", ">= 120s waiting")
    if jobs["terminal_jobs"] >= 5 and jobs["failure_rate"] >= 0.2:
        add("JOB_FAILURE_RATE", ">= 20% of at least 5 terminal jobs in 24h")
    if api["sample_requests"] >= 20:
        if api["server_error_rate"] >= 0.05:
            add("API_ERROR_RATE", ">= 5% of at least 20 sampled requests")
        if api["p95_latency_ms"] >= 1000:
            add("API_P95_LATENCY", ">= 1000ms with at least 20 sampled requests")
    return flags


def operations_snapshot(db: Session) -> dict:
    now = db_now(db)
    jobs = job_metrics(db, now)
    ai = ai_metrics(db, now)
    api = request_metrics.snapshot()
    broker = redis_metrics()
    return {
        "observed_at": now.isoformat(),
        "database": "connected",
        "api": api,
        "jobs": jobs,
        "redis": broker,
        "ai": ai,
        "alerts": alerts(api, jobs, broker),
    }
