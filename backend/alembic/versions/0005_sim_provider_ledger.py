"""Create the persistent simulated provider operation ledger."""

import sqlalchemy as sa
from alembic import op


revision = "0005_sim_provider_ledger"
down_revision = "0004_confirmation_cohort"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sim_provider_operations",
        sa.Column("operation_key", sa.Text(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("method_reference", sa.Text()),
        sa.Column("target_charge_key", sa.Text()),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["target_charge_key"], ["sim_provider_operations.operation_key"],
            name="fk_sim_provider_operations_target", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "kind IN ('charge', 'refund', 'reversal')", name="ck_sim_provider_operations_kind",
        ),
        sa.CheckConstraint("amount_minor >= 0", name="ck_sim_provider_operations_amount"),
        sa.CheckConstraint(
            "(kind = 'charge' AND method_reference IS NOT NULL AND target_charge_key IS NULL) OR "
            "(kind IN ('refund', 'reversal') AND method_reference IS NULL AND target_charge_key IS NOT NULL)",
            name="ck_sim_provider_operations_payload",
        ),
        sa.CheckConstraint(
            "outcome = 'succeeded' OR (kind = 'charge' AND outcome IN ('declined', 'suppressed'))",
            name="ck_sim_provider_operations_outcome",
        ),
    )
    op.create_index(
        "uq_sim_provider_operations_successful_adjustment", "sim_provider_operations", ["target_charge_key"],
        unique=True, postgresql_where=sa.text("target_charge_key IS NOT NULL AND outcome = 'succeeded'"),
    )


def downgrade() -> None:
    op.drop_table("sim_provider_operations")
