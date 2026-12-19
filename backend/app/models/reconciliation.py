"""Run-scoped immutable reconciliation snapshots and findings."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"
    __table_args__ = (
        CheckConstraint(
            "invoice_count >= 0 AND matched_count >= 0 "
            "AND matched_count <= invoice_count AND anomaly_count >= 0",
            name="valid_counts",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    engine_version: Mapped[str] = mapped_column(String(32))
    invoice_count: Mapped[int]
    matched_count: Mapped[int]
    anomaly_count: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReconciliationSource(Base):
    __tablename__ = "reconciliation_sources"
    __table_args__ = (
        UniqueConstraint("run_id", "document_id", name="uq_source_run_document"),
        CheckConstraint("position >= 0 AND row_count > 0", name="valid_position_rows"),
    )

    run_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="RESTRICT"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    document_type: Mapped[str] = mapped_column(String(50))
    checksum: Mapped[str] = mapped_column(String(64))
    row_count: Mapped[int]
    normalized_rows: Mapped[list[dict]] = mapped_column(JSONB, deferred=True)


class ReconciliationInvoice(Base):
    __tablename__ = "reconciliation_invoices"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "source_document_id"],
            ["reconciliation_sources.run_id", "reconciliation_sources.document_id"],
            name="fk_invoice_result_run_source",
            ondelete="CASCADE",
        ),
        UniqueConstraint("run_id", "position", name="uq_invoice_result_position"),
        UniqueConstraint(
            "run_id",
            "source_document_id",
            "supplier_code",
            "invoice_number",
            name="uq_invoice_result_identity",
        ),
        CheckConstraint("position >= 0 AND anomaly_count >= 0", name="valid_counts"),
        CheckConstraint("matched = (anomaly_count = 0)", name="matched_consistency"),
        Index("ix_invoice_result_run_matched", "run_id", "matched", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int]
    source_document_id: Mapped[int]
    position: Mapped[int]
    supplier_code: Mapped[str] = mapped_column(String(50))
    invoice_number: Mapped[str] = mapped_column(String(100))
    po_number: Mapped[str] = mapped_column(String(100))
    matched: Mapped[bool]
    anomaly_count: Mapped[int]


class ReconciliationAnomaly(Base):
    __tablename__ = "reconciliation_anomalies"
    __table_args__ = (
        CheckConstraint("evidence_count > 0", name="positive_evidence"),
        Index("ix_anomaly_result_code", "invoice_result_id", "code"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_result_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_invoices.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(String(40))
    field: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(String(255))
    expected: Mapped[str | None] = mapped_column(String(255))
    actual: Mapped[str | None] = mapped_column(String(255))
    difference: Mapped[str | None] = mapped_column(String(100))
    evidence: Mapped[list[dict]] = mapped_column(JSONB)
    evidence_count: Mapped[int]
