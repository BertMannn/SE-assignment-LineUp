"""Create the P5.01 payment method and enrollment tables."""

import sqlalchemy as sa
from alembic import op


revision = "0003_availability_data"
down_revision = "0002_activity_schedule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_methods",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("player_id", sa.Uuid(), nullable=False),
        sa.Column("provider_reference", sa.Text(), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["player_id"], ["users.id"], name="fk_payment_methods_player", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("provider_reference", name="uq_payment_methods_provider_reference"),
        sa.UniqueConstraint("id", "player_id", name="uq_payment_methods_id_player_id"),
    )
    op.create_index("ix_payment_methods_player_id", "payment_methods", ["player_id"])

    op.create_table(
        "enrollments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("activity_id", sa.Uuid(), nullable=False),
        sa.Column("player_id", sa.Uuid(), nullable=False),
        sa.Column("payment_method_id", sa.Uuid(), nullable=False),
        sa.Column("participation_state", sa.Text(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["activity_id"], ["activities.id"], name="fk_enrollments_activity", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"], ["users.id"], name="fk_enrollments_player", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_method_id", "player_id"], ["payment_methods.id", "payment_methods.player_id"],
            name="fk_enrollments_payment_method_owner", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "participation_state IN ('holding_place', 'cancelled_by_player', "
            "'removed_for_payment_failure', 'cancelled_by_activity')",
            name="ck_enrollments_participation_state",
        ),
        sa.CheckConstraint(
            "(participation_state = 'holding_place' AND ended_at IS NULL) OR "
            "(participation_state <> 'holding_place' AND ended_at IS NOT NULL AND ended_at >= accepted_at)",
            name="ck_enrollments_participation_timestamps",
        ),
    )
    op.create_index(
        "uq_enrollments_held_activity_player", "enrollments", ["activity_id", "player_id"],
        unique=True, postgresql_where=sa.text("participation_state = 'holding_place'"),
    )
    op.create_index("ix_enrollments_player_accepted_at", "enrollments", ["player_id", "accepted_at"])


def downgrade() -> None:
    op.drop_table("enrollments")
    op.drop_table("payment_methods")
