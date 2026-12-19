from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AnomalyReview(Base):
    """An immutable manual decision; does not change deterministic findings."""

    __tablename__ = "anomaly_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('ACCEPT', 'REJECT')", name="valid_decision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    anomaly_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_anomalies.id", ondelete="RESTRICT"), unique=True
    )
    explanation_id: Mapped[int | None] = mapped_column(
        ForeignKey("anomaly_explanations.id", ondelete="RESTRICT")
    )
    reviewer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decision: Mapped[str] = mapped_column(String(10))
    note: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BusinessReport(Base):
    __tablename__ = "business_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"), index=True
    )
    generated_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
