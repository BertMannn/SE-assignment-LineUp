"""Persist in-app notifications."""

import sqlalchemy as sa
from alembic import op

revision = "0007_notifications"
down_revision = "0006_payment_adjustments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("enrollment_id", sa.Uuid(), sa.ForeignKey("enrollments.id"), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "type IN ('activity_confirmed', 'activity_cancelled', 'payment_failed')",
            name="ck_notifications_type",
        ),
        sa.UniqueConstraint("enrollment_id", "type", name="uq_notifications_enrollment_type"),
    )


def downgrade() -> None:
    op.drop_table("notifications")
