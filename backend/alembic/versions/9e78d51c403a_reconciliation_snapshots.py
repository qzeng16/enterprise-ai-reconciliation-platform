"""Persist immutable reconciliation snapshots and findings.

Revision ID: 9e78d51c403a
Revises: 155a78e36ecf
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "9e78d51c403a"
down_revision = "155a78e36ecf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("engine_version", sa.String(length=32), nullable=False),
        sa.Column("invoice_count", sa.Integer(), nullable=False),
        sa.Column("matched_count", sa.Integer(), nullable=False),
        sa.Column("anomaly_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "invoice_count >= 0 AND matched_count >= 0 "
            "AND matched_count <= invoice_count AND anomaly_count >= 0",
            name=op.f("ck_reconciliation_runs_valid_counts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_runs")),
        sa.UniqueConstraint(
            "fingerprint", name=op.f("uq_reconciliation_runs_fingerprint")
        ),
    )
    op.create_table(
        "reconciliation_sources",
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("document_type", sa.String(length=50), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column(
            "normalized_rows", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.CheckConstraint(
            "position >= 0 AND row_count > 0",
            name=op.f("ck_reconciliation_sources_valid_position_rows"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_reconciliation_sources_document_id_documents"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["reconciliation_runs.id"],
            name=op.f("fk_reconciliation_sources_run_id_reconciliation_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "run_id", "position", name=op.f("pk_reconciliation_sources")
        ),
        sa.UniqueConstraint("run_id", "document_id", name="uq_source_run_document"),
    )
    op.create_index(
        op.f("ix_reconciliation_sources_document_id"),
        "reconciliation_sources",
        ["document_id"],
        unique=False,
    )
    op.create_table(
        "reconciliation_invoices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("source_document_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("supplier_code", sa.String(length=50), nullable=False),
        sa.Column("invoice_number", sa.String(length=100), nullable=False),
        sa.Column("po_number", sa.String(length=100), nullable=False),
        sa.Column("matched", sa.Boolean(), nullable=False),
        sa.Column("anomaly_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "matched = (anomaly_count = 0)",
            name=op.f("ck_reconciliation_invoices_matched_consistency"),
        ),
        sa.CheckConstraint(
            "position >= 0 AND anomaly_count >= 0",
            name=op.f("ck_reconciliation_invoices_valid_counts"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "source_document_id"],
            ["reconciliation_sources.run_id", "reconciliation_sources.document_id"],
            name="fk_invoice_result_run_source",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_invoices")),
        sa.UniqueConstraint("run_id", "position", name="uq_invoice_result_position"),
        sa.UniqueConstraint(
            "run_id",
            "source_document_id",
            "supplier_code",
            "invoice_number",
            name="uq_invoice_result_identity",
        ),
    )
    op.create_index(
        "ix_invoice_result_run_matched",
        "reconciliation_invoices",
        ["run_id", "matched", "position"],
        unique=False,
    )
    op.create_table(
        "reconciliation_anomalies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_result_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("field", sa.String(length=80), nullable=False),
        sa.Column("message", sa.String(length=255), nullable=False),
        sa.Column("expected", sa.String(length=255), nullable=True),
        sa.Column("actual", sa.String(length=255), nullable=True),
        sa.Column("difference", sa.String(length=100), nullable=True),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "evidence_count > 0",
            name=op.f("ck_reconciliation_anomalies_positive_evidence"),
        ),
        sa.ForeignKeyConstraint(
            ["invoice_result_id"],
            ["reconciliation_invoices.id"],
            name=op.f(
                "fk_reconciliation_anomalies_invoice_result_id_reconciliation_invoices"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_anomalies")),
    )
    op.create_index(
        "ix_anomaly_result_code",
        "reconciliation_anomalies",
        ["invoice_result_id", "code"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_anomaly_result_code", table_name="reconciliation_anomalies")
    op.drop_table("reconciliation_anomalies")
    op.drop_index("ix_invoice_result_run_matched", table_name="reconciliation_invoices")
    op.drop_table("reconciliation_invoices")
    op.drop_index(
        op.f("ix_reconciliation_sources_document_id"),
        table_name="reconciliation_sources",
    )
    op.drop_table("reconciliation_sources")
    op.drop_table("reconciliation_runs")
