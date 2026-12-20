"""Process a claimed job using independent SQLAlchemy transaction boundaries."""

from collections.abc import Callable
from time import perf_counter
from uuid import UUID

from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session

from app.core.observability import event
from app.domain.reconciliation import ReconciliationInputError
from app.integrations.llm.provider import (
    AIInvalidOutput,
    AIProviderError,
    AIUnavailable,
    LLMProvider,
)
from app.integrations.storage.base import ObjectStorage
from app.models.auth import User
from app.schemas.auth import Role
from app.services.ai_service import (
    AIConflict,
    AIInputError,
    AIMissingResource,
    AIService,
)
from app.services.job_service import ClaimedJob, claim, finish
from app.services.reconciliation_service import (
    InvalidRunInput,
    MissingDocumentError,
    ReconciliationService,
    SourceIntegrityError,
)

SessionFactory = Callable[[], Session]


def perform(
    db: Session, job: ClaimedJob, storage: ObjectStorage, provider: LLMProvider
) -> dict:
    if job.actor_id is not None:
        actor = db.get(User, job.actor_id)
        if (
            actor is None
            or not actor.is_active
            or actor.role not in {Role.ADMIN, Role.ANALYST}
        ):
            raise AIConflict("Job requester no longer has processing access")
    if job.kind == "RECONCILE":
        record, _ = ReconciliationService(db, storage).create(
            job.payload["document_ids"], actor_id=job.actor_id
        )
        return {"resource_type": "reconciliation", "resource_id": record.id}
    ai = AIService(db, storage, provider)
    if job.kind == "EXTRACT":
        record, _ = ai.create_extraction(job.payload["document_id"], job.actor_id)
        return {"resource_type": "extraction", "resource_id": record.id}
    if job.kind == "EXPLAIN":
        record, _ = ai.create_explanation(job.payload["anomaly_id"], job.actor_id)
        return {"resource_type": "explanation", "resource_id": record.id}
    raise ValueError("Unknown job kind")


def classify(exc: Exception) -> tuple[str, str, bool]:
    if isinstance(exc, AIProviderError):
        return "PROVIDER_ERROR", "AI provider request failed", exc.retryable
    if isinstance(exc, (OperationalError, InterfaceError)):
        return "DATABASE_UNAVAILABLE", "Database operation failed", True
    if isinstance(exc, AIUnavailable):
        return "AI_DISABLED", "AI is disabled or not configured", False
    if isinstance(exc, AIInvalidOutput):
        return "AI_INVALID_OUTPUT", "AI response failed validation", False
    if isinstance(exc, (MissingDocumentError, AIMissingResource)):
        return "RESOURCE_NOT_FOUND", "Input resource was not found", False
    if isinstance(
        exc, (InvalidRunInput, ReconciliationInputError, AIConflict, AIInputError)
    ):
        return "INVALID_INPUT", "Input failed business validation", False
    if isinstance(exc, (SourceIntegrityError, OSError)):
        return "SOURCE_ERROR", "Stored document could not be verified or read", False
    return "INTERNAL_ERROR", "Job failed unexpectedly", False


def execute_job(
    job_id: UUID,
    session_factory: SessionFactory,
    storage: ObjectStorage,
    provider_factory: Callable[[], LLMProvider],
) -> None:
    with session_factory() as db:
        claimed = claim(db, job_id)
    if claimed is None:
        return
    started = perf_counter()
    tags = {
        "job_id": str(job_id),
        "kind": claimed.kind,
        "attempt": claimed.attempt_count,
    }
    event("job_started", **tags)
    try:
        with session_factory() as db:
            result = perform(db, claimed, storage, provider_factory())
    except Exception as exc:
        code, message, retryable = classify(exc)
        with session_factory() as db:
            finalized = finish(db, claimed, error=(code, message), retryable=retryable)
        event(
            "job_attempt_failed",
            **tags,
            error_code=code,
            retryable=retryable,
            finalized=finalized,
            duration_ms=round((perf_counter() - started) * 1000, 3),
        )
        return
    with session_factory() as db:
        finalized = finish(db, claimed, result=result)
    event(
        "job_attempt_finished",
        **tags,
        finalized=finalized,
        duration_ms=round((perf_counter() - started) * 1000, 3),
    )
