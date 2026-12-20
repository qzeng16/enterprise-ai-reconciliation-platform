"""Durable queue state transitions and transactional dispatch reservation."""

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.queue_config import DISPATCH_LEASE_SECONDS, LEASE_SECONDS, queue_settings
from app.models.job import ProcessingJob
from app.schemas.job import JobRequest, JobStatus
from app.services.audit import record_event
from app.services.document_lifecycle import (
    DocumentLifecycleConflict,
    lock_documents,
    reject_archived,
)

logger = logging.getLogger(__name__)
Publisher = Callable[[UUID], None]
WAITING = (JobStatus.PENDING, JobStatus.RETRY_WAIT)


class JobNotFound(ValueError):
    pass


class JobConflict(ValueError):
    pass


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    kind: str
    payload: dict
    token: UUID
    attempt_count: int
    actor_id: int | None


def db_now(db: Session) -> datetime:
    # The database clock is shared across API, dispatcher and worker hosts.
    return db.scalar(select(func.clock_timestamp()))


def find_job(db: Session, job_id: UUID) -> ProcessingJob:
    job = db.get(ProcessingJob, job_id, populate_existing=True)
    if job is None:
        raise JobNotFound("Job not found")
    return job


def _check_job_documents(db: Session, kind: str, payload: dict) -> None:
    ids = []
    if kind == "EXTRACT":
        ids = [payload["document_id"]]
    elif kind == "RECONCILE":
        ids = payload["document_ids"]
    if ids:
        try:
            reject_archived(lock_documents(db, ids))
        except DocumentLifecycleConflict as exc:
            raise JobConflict(str(exc)) from exc


def submit(
    db: Session, request: JobRequest, actor_id: int | None = None
) -> tuple[ProcessingJob, bool]:
    payload = request.model_dump(mode="json", exclude={"kind"})
    _check_job_documents(db, request.kind, payload)
    fingerprint = hashlib.sha256(
        json.dumps(
            ["jobs-v1", request.kind, payload], sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    now = db_now(db)
    job_id = db.scalar(
        insert(ProcessingJob)
        .values(
            fingerprint=fingerprint,
            created_by=actor_id,
            requested_by=actor_id,
            kind=request.kind,
            payload=payload,
            status=JobStatus.PENDING,
            attempt_count=0,
            total_attempts=0,
            max_attempts=queue_settings.job_max_attempts,
            manual_retry_count=0,
            available_at=now,
            dispatch_after=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["fingerprint"])
        .returning(ProcessingJob.id)
    )
    job = db.scalar(
        select(ProcessingJob).where(ProcessingJob.fingerprint == fingerprint)
    )
    if job is None:
        raise RuntimeError("Committed job not available")
    if actor_id is not None:
        record_event(
            db,
            actor_id,
            "JOB_SUBMITTED" if job_id is not None else "JOB_REUSED",
            "job",
            job.id,
            {"kind": job.kind},
        )
    db.commit()
    return job, job_id is not None


def _clear_lease(job: ProcessingJob) -> None:
    job.lease_token = None
    job.lease_until = None


def _failed(job: ProcessingJob, now: datetime, code: str, message: str) -> None:
    job.status = JobStatus.FAILED
    job.finished_at = now
    job.result = None
    job.error_code = code
    job.error_message = message
    job.updated_at = now
    _clear_lease(job)


def _recover_expired(job: ProcessingJob, now: datetime) -> bool:
    """Recover a locked expired job; exhausted jobs become terminal."""
    if job.attempt_count >= job.max_attempts:
        _failed(job, now, "WORKER_LOST", "Worker lease expired; retry budget exhausted")
        return False
    job.status = JobStatus.RETRY_WAIT
    job.error_code = "WORKER_LOST"
    job.error_message = "Worker lease expired; job will be retried"
    job.available_at = now
    job.dispatch_after = now
    job.updated_at = now
    _clear_lease(job)
    return True


def dispatch_due(
    db: Session, publish: Publisher, *, job_id: UUID | None = None, limit: int = 50
) -> tuple[int, int]:
    """Reserve due jobs in PostgreSQL, then publish outside the transaction.

    The reservation expires even if a process dies before publishing.
    Duplicate messages are allowed; claim() prevents concurrent execution.
    """
    now = db_now(db)
    stmt = select(ProcessingJob).where(
        or_(
            and_(
                ProcessingJob.status.in_(WAITING),
                ProcessingJob.available_at <= now,
                ProcessingJob.dispatch_after <= now,
            ),
            and_(
                ProcessingJob.status == JobStatus.RUNNING,
                ProcessingJob.lease_until <= now,
            ),
        )
    )
    if job_id is not None:
        stmt = stmt.where(ProcessingJob.id == job_id)
    rows = db.scalars(
        stmt.order_by(ProcessingJob.available_at, ProcessingJob.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    reserved = []
    for job in rows:
        if job.status == JobStatus.RUNNING and not _recover_expired(job, now):
            continue
        if job.attempt_count >= job.max_attempts:
            _failed(job, now, "ATTEMPTS_EXHAUSTED", "Retry budget exhausted")
            continue
        job.dispatch_after = now + timedelta(seconds=DISPATCH_LEASE_SECONDS)
        job.updated_at = now
        reserved.append(job.id)
    db.commit()
    sent = failed = 0
    for reserved_id in reserved:
        try:
            publish(reserved_id)
            sent += 1
        except Exception as exc:
            failed += 1
            # A lost broker acknowledgment is ambiguous. Leave the durable
            # reservation to expire rather than making a second immediate send.
            logger.warning(
                "Job dispatch failed job_id=%s error_type=%s",
                reserved_id,
                type(exc).__name__,
            )
    return sent, failed


def claim(db: Session, job_id: UUID) -> ClaimedJob | None:
    now = db_now(db)
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        db.rollback()
        return None
    if job.status == JobStatus.RUNNING and job.lease_until <= now:
        if not _recover_expired(job, now):
            db.commit()
            return None
    if job.status not in WAITING or job.available_at > now:
        db.rollback()
        return None
    if job.attempt_count >= job.max_attempts:
        _failed(job, now, "ATTEMPTS_EXHAUSTED", "Retry budget exhausted")
        db.commit()
        return None
    token = uuid4()
    job.status = JobStatus.RUNNING
    job.attempt_count += 1
    job.total_attempts += 1
    job.lease_token = token
    job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    job.started_at = now
    job.finished_at = None
    job.error_code = None
    job.error_message = None
    job.updated_at = now
    claimed = ClaimedJob(
        job.id, job.kind, dict(job.payload), token, job.attempt_count, job.requested_by
    )
    db.commit()
    return claimed


def finish(
    db: Session,
    claimed: ClaimedJob,
    *,
    result: dict | None = None,
    error: tuple[str, str] | None = None,
    retryable: bool = False,
) -> bool:
    if (result is None) == (error is None):
        raise ValueError("Provide exactly one result or error")
    now = db_now(db)
    job = db.scalar(
        select(ProcessingJob)
        .where(
            ProcessingJob.id == claimed.id,
            ProcessingJob.status == JobStatus.RUNNING,
            ProcessingJob.lease_token == claimed.token,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        db.rollback()
        return False
    # An expired lease may not be finalized by an old worker.
    if job.lease_until <= now:
        db.rollback()
        return False
    if result is not None:
        job.status = JobStatus.SUCCEEDED
        job.result = result
        job.finished_at = now
        job.error_code = None
        job.error_message = None
        _clear_lease(job)
    elif retryable and job.attempt_count < job.max_attempts:
        delay = min(
            300, queue_settings.job_retry_base_seconds * 2 ** (job.attempt_count - 1)
        )
        job.status = JobStatus.RETRY_WAIT
        job.available_at = now + timedelta(seconds=delay)
        job.dispatch_after = job.available_at
        job.error_code, job.error_message = error
        _clear_lease(job)
    else:
        _failed(job, now, *error)
    job.updated_at = now
    db.commit()
    return True


def retry_failed(
    db: Session, job_id: UUID, actor_id: int | None = None
) -> ProcessingJob:
    now = db_now(db)
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        raise JobNotFound("Job not found")
    if job.status != JobStatus.FAILED:
        raise JobConflict("Only a failed job can be manually retried")
    _check_job_documents(db, job.kind, job.payload)
    job.status = JobStatus.PENDING
    job.manual_retry_count += 1
    job.requested_by = actor_id
    if actor_id is not None:
        record_event(db, actor_id, "JOB_RETRIED", "job", job.id)
    job.attempt_count = 0
    job.available_at = now
    job.dispatch_after = now
    job.started_at = None
    job.finished_at = None
    job.error_code = None
    job.error_message = None
    job.updated_at = now
    db.commit()
    return job
