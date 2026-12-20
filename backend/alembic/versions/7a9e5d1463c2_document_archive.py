"""Keep deleted documents as evidence while excluding them from active work."""

import sqlalchemy as sa

from alembic import op

revision = "7a9e5d1463c2"
down_revision = "2b613fd49c80"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("documents", "archived_at")
