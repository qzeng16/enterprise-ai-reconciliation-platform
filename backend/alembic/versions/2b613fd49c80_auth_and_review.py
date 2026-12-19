"""Add users, audit events, human reviews and business reports."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2b613fd49c80"
down_revision = "e4c50ea813bd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('ADMIN', 'ANALYST', 'REVIEWER', 'VIEWER')",
            name=op.f("ck_users_valid_role"),
        ),
        sa.CheckConstraint(
            "token_version >= 0 AND failed_attempts >= 0",
            name=op.f("ck_users_valid_counters"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=48), nullable=False),
        sa.Column("resource_type", sa.String(length=40), nullable=False),
        sa.Column("resource_id", sa.String(length=100), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_audit_events_actor_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_action"), "audit_events", ["action"], unique=False
    )
    op.create_index(
        op.f("ix_audit_events_actor_id"), "audit_events", ["actor_id"], unique=False
    )
    op.create_index(
        op.f("ix_audit_events_created_at"), "audit_events", ["created_at"], unique=False
    )
    op.create_table(
        "business_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("generated_by", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["generated_by"],
            ["users.id"],
            name=op.f("fk_business_reports_generated_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["reconciliation_runs.id"],
            name=op.f("fk_business_reports_run_id_reconciliation_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_business_reports")),
    )
    op.create_index(
        op.f("ix_business_reports_run_id"), "business_reports", ["run_id"], unique=False
    )
    op.create_table(
        "anomaly_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("anomaly_id", sa.Integer(), nullable=False),
        sa.Column("explanation_id", sa.Integer(), nullable=True),
        sa.Column("reviewer_id", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('ACCEPT', 'REJECT')",
            name=op.f("ck_anomaly_reviews_valid_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["anomaly_id"],
            ["reconciliation_anomalies.id"],
            name=op.f("fk_anomaly_reviews_anomaly_id_reconciliation_anomalies"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["explanation_id"],
            ["anomaly_explanations.id"],
            name=op.f("fk_anomaly_reviews_explanation_id_anomaly_explanations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
            name=op.f("fk_anomaly_reviews_reviewer_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_anomaly_reviews")),
        sa.UniqueConstraint("anomaly_id", name=op.f("uq_anomaly_reviews_anomaly_id")),
    )
    op.add_column(
        "document_extractions", sa.Column("reviewed_by", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_document_extractions_reviewed_by_users"),
        "document_extractions",
        "users",
        ["reviewed_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column(
        "processing_jobs", sa.Column("created_by", sa.Integer(), nullable=True)
    )
    op.add_column(
        "processing_jobs", sa.Column("requested_by", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_processing_jobs_requested_by_users"),
        "processing_jobs",
        "users",
        ["requested_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_processing_jobs_created_by_users"),
        "processing_jobs",
        "users",
        ["created_by"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_processing_jobs_created_by_users"),
        "processing_jobs",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_processing_jobs_requested_by_users"),
        "processing_jobs",
        type_="foreignkey",
    )
    op.drop_column("processing_jobs", "requested_by")
    op.drop_column("processing_jobs", "created_by")
    op.drop_constraint(
        op.f("fk_document_extractions_reviewed_by_users"),
        "document_extractions",
        type_="foreignkey",
    )
    op.drop_column("document_extractions", "reviewed_by")
    op.drop_table("anomaly_reviews")
    op.drop_index(op.f("ix_business_reports_run_id"), table_name="business_reports")
    op.drop_table("business_reports")
    op.drop_index(op.f("ix_audit_events_created_at"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_actor_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_action"), table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_table("users")
