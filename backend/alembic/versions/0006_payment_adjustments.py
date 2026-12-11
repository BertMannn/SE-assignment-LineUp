"""Persist full adjustments against successful charge attempts."""

import sqlalchemy as sa
from alembic import op


revision = "0006_payment_adjustments"
down_revision = "0005_sim_provider_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_adjustments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("charge_attempt_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("provider_reference", sa.Text()),
        sa.Column("last_error_code", sa.Text()),
        sa.ForeignKeyConstraint(
            ["charge_attempt_id"], ["payment_attempts.id"],
            name="fk_payment_adjustments_charge_attempt", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("charge_attempt_id", name="uq_payment_adjustments_charge_attempt"),
        sa.CheckConstraint("kind IN ('refund', 'reversal')", name="ck_payment_adjustments_kind"),
        sa.CheckConstraint(
            "state IN ('requested', 'resolving', 'succeeded', 'needs_attention')",
            name="ck_payment_adjustments_state",
        ),
        sa.CheckConstraint(
            "(state = 'succeeded' AND completed_at IS NOT NULL AND completed_at >= requested_at "
            "AND provider_reference IS NOT NULL AND provider_reference <> '') OR "
            "(state <> 'succeeded' AND completed_at IS NULL AND provider_reference IS NULL)",
            name="ck_payment_adjustments_completion",
        ),
        sa.CheckConstraint(
            "(state = 'needs_attention' AND last_error_code IS NOT NULL "
            "AND last_error_code ~ '^[a-z][a-z0-9_]{0,63}$') OR "
            "(state <> 'needs_attention' AND last_error_code IS NULL)",
            name="ck_payment_adjustments_error_code",
        ),
    )


def downgrade() -> None:
    op.drop_table("payment_adjustments")
