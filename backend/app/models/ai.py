"""AI artifacts are separate from deterministic findings and raw documents."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentExtraction(Base):
    __tablename__ = "document_extractions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING_REVIEW', 'ACCEPTED', 'REJECTED')",
            name="review_status",
        ),
        CheckConstraint(
            "(status = 'PENDING_REVIEW') = (reviewed_at IS NULL)",
            name="review_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="RESTRICT"), unique=True
    )
    checksum: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), server_default="PENDING_REVIEW")
    normalized_rows: Mapped[list[dict]] = mapped_column(JSONB)
    evidence: Mapped[list[dict]] = mapped_column(JSONB)
    usage: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )


class AnomalyExplanation(Base):
    __tablename__ = "anomaly_explanations"

    id: Mapped[int] = mapped_column(primary_key=True)
    anomaly_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_anomalies.id", ondelete="CASCADE"), unique=True
    )
    suggestions: Mapped[list[dict]] = mapped_column(JSONB)
    evidence: Mapped[list[dict]] = mapped_column(JSONB)
    usage: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
