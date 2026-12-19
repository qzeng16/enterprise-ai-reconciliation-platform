"""Persist durable, recoverable background processing jobs.

Revision ID: e4c50ea813bd
Revises: bed42acd8a10
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e4c50ea813bd"
down_revision = "bed42acd8a10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("total_attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("manual_retry_count", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatch_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("error_message", sa.String(length=255), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'RUNNING') = (lease_token IS NOT NULL "
            "AND lease_until IS NOT NULL) "
            "AND (lease_token IS NULL) = (lease_until IS NULL)",
            name=op.f("ck_processing_jobs_valid_lease"),
        ),
        sa.CheckConstraint(
            "(status = 'SUCCEEDED') = (result IS NOT NULL)",
            name=op.f("ck_processing_jobs_valid_result"),
        ),
        sa.CheckConstraint(
            "(status IN ('SUCCEEDED', 'FAILED')) = (finished_at IS NOT NULL)",
            name=op.f("ck_processing_jobs_valid_finished_at"),
        ),
        sa.CheckConstraint(
            "kind IN ('EXTRACT', 'RECONCILE', 'EXPLAIN')",
            name=op.f("ck_processing_jobs_valid_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'RETRY_WAIT', 'SUCCEEDED', 'FAILED')",
            name=op.f("ck_processing_jobs_valid_status"),
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts BETWEEN 1 AND 10 "
            "AND attempt_count <= max_attempts AND total_attempts >= attempt_count "
            "AND manual_retry_count >= 0",
            name=op.f("ck_processing_jobs_valid_attempts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_processing_jobs")),
        sa.UniqueConstraint("fingerprint", name=op.f("uq_processing_jobs_fingerprint")),
    )
    op.create_index(
        "ix_jobs_dispatch",
        "processing_jobs",
        ["status", "dispatch_after", "available_at"],
        unique=False,
    )
    op.create_index(
        "ix_jobs_lease", "processing_jobs", ["status", "lease_until"], unique=False
    )
    op.create_index(
        op.f("ix_processing_jobs_created_at"),
        "processing_jobs",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_processing_jobs_created_at"), table_name="processing_jobs")
    op.drop_index("ix_jobs_lease", table_name="processing_jobs")
    op.drop_index("ix_jobs_dispatch", table_name="processing_jobs")
    op.drop_table("processing_jobs")
