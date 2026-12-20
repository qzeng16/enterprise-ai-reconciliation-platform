"""Coordinate logical deletion and processing without losing source evidence."""

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models import Document
from app.models.job import ProcessingJob
from app.services.audit import record_event


class DocumentLifecycleConflict(ValueError):
    pass


class DocumentNotFound(ValueError):
    pass


def lock_documents(db: Session, ids: list[int]) -> list[Document]:
    # Acquire locks in a consistent order across submissions and deletions.
    return list(
        db.scalars(
            select(Document)
            .where(Document.id.in_(ids))
            .order_by(Document.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def reject_archived(documents: list[Document]) -> None:
    if any(doc.archived_at is not None for doc in documents):
        raise DocumentLifecycleConflict(
            "A deleted document cannot be used for new processing"
        )


def archive_document(db: Session, document_id: int, actor_id: int) -> None:
    docs = lock_documents(db, [document_id])
    if not docs:
        raise DocumentNotFound("Document not found")
    doc = docs[0]
    if doc.archived_at is not None:
        # Repeated DELETE is safe and does not duplicate audit records.
        db.commit()
        return
    active_job = db.scalar(
        select(ProcessingJob.id)
        .where(
            ProcessingJob.status.in_(("PENDING", "RUNNING", "RETRY_WAIT")),
            or_(
                and_(
                    ProcessingJob.kind == "RECONCILE",
                    ProcessingJob.payload.contains({"document_ids": [document_id]}),
                ),
                and_(
                    ProcessingJob.kind == "EXTRACT",
                    ProcessingJob.payload.contains({"document_id": document_id}),
                ),
            ),
        )
        .limit(1)
    )
    if active_job is not None:
        raise DocumentLifecycleConflict(
            "This document is in an active processing job. Wait until it finishes."
        )
    doc.archived_at = db.scalar(select(func.now()))
    record_event(db, actor_id, "DOCUMENT_DELETED", "document", document_id)
    db.commit()
