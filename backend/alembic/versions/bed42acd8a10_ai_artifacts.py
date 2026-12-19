"""Persist independently reviewable AI extraction and explanation artifacts.

Revision ID: bed42acd8a10
Revises: 9e78d51c403a
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "bed42acd8a10"
down_revision = "9e78d51c403a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_extractions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="PENDING_REVIEW",
            nullable=False,
        ),
        sa.Column(
            "normalized_rows", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'PENDING_REVIEW') = (reviewed_at IS NULL)",
            name=op.f("ck_document_extractions_review_timestamp"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING_REVIEW', 'ACCEPTED', 'REJECTED')",
            name=op.f("ck_document_extractions_review_status"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_extractions_document_id_documents"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_extractions")),
        sa.UniqueConstraint(
            "document_id", name=op.f("uq_document_extractions_document_id")
        ),
    )
    op.create_table(
        "anomaly_explanations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("anomaly_id", sa.Integer(), nullable=False),
        sa.Column(
            "suggestions", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["anomaly_id"],
            ["reconciliation_anomalies.id"],
            name=op.f("fk_anomaly_explanations_anomaly_id_reconciliation_anomalies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_anomaly_explanations")),
        sa.UniqueConstraint(
            "anomaly_id", name=op.f("uq_anomaly_explanations_anomaly_id")
        ),
    )


def downgrade() -> None:
    op.drop_table("anomaly_explanations")
    op.drop_table("document_extractions")
