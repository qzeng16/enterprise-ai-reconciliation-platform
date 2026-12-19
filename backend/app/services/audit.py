"""Add safe, structured audit records within the caller's transaction."""

from sqlalchemy.orm import Session

from app.models.auth import AuditEvent


def record_event(
    db: Session,
    actor_id: int | None,
    action: str,
    resource_type: str,
    resource_id: int | str,
    details: dict | None = None,
) -> None:
    # Callers supply only explicit metadata; never request bodies, passwords,
    # tokens, provider content, or raw business documents.
    db.add(
        AuditEvent(
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            details=details or {},
        )
    )
