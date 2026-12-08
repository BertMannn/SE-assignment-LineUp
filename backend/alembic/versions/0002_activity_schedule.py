"""Create the P4.01 activity table and court scheduling exclusion."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ExcludeConstraint


revision = "0002_activity_schedule"
down_revision = "0001_identity_venue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "activities",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("court_id", sa.Uuid(), nullable=False),
        sa.Column("sport", sa.Text(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enrollment_deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancellation_deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minimum_participants", sa.Integer(), nullable=False),
        sa.Column("maximum_participants", sa.Integer(), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False),
        sa.Column("confirmation_state", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["court_id"], ["courts.id"], name="fk_activities_court", ondelete="RESTRICT"
        ),
        sa.CheckConstraint("minimum_participants > 0", name="ck_activities_positive_minimum"),
        sa.CheckConstraint("maximum_participants > 0", name="ck_activities_positive_maximum"),
        sa.CheckConstraint(
            "minimum_participants <= maximum_participants", name="ck_activities_participant_limits"
        ),
        sa.CheckConstraint("starts_at < ends_at", name="ck_activities_start_before_end"),
        sa.CheckConstraint(
            "enrollment_deadline_at <= starts_at", name="ck_activities_enrollment_deadline"
        ),
        sa.CheckConstraint(
            "cancellation_deadline_at <= starts_at", name="ck_activities_cancellation_deadline"
        ),
        sa.CheckConstraint("price_minor >= 0", name="ck_activities_nonnegative_price"),
        sa.CheckConstraint(
            "confirmation_state IN ('pending', 'payment_processing', 'confirmed', 'cancelled')",
            name="ck_activities_confirmation_state",
        ),
        ExcludeConstraint(
            ("court_id", "="),
            (sa.text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            name="ex_activities_court_schedule",
            where=sa.text("confirmation_state <> 'cancelled'"),
            using="gist",
        ),
    )
    op.create_index("ix_activities_sport_starts_at", "activities", ["sport", "starts_at"])
    op.create_index(
        "ix_activities_unconfirmed_enrollment_deadline",
        "activities",
        ["enrollment_deadline_at"],
        postgresql_where=sa.text("confirmation_state IN ('pending', 'payment_processing')"),
    )


def downgrade() -> None:
    op.drop_table("activities")
    # The extension is database-wide and may already serve other tables.
