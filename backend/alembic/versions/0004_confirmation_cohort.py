"""Create the P7.01 confirmation run, payment, and payment attempt tables."""

import sqlalchemy as sa
from alembic import op


revision = "0004_confirmation_cohort"
down_revision = "0003_availability_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "confirmation_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("activity_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["activity_id"], ["activities.id"], name="fk_confirmation_runs_activity", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "state IN ('collecting', 'compensating', 'succeeded', 'unsuccessful')",
            name="ck_confirmation_runs_state",
        ),
        sa.CheckConstraint(
            "(state IN ('compensating', 'unsuccessful') AND failure_reason IS NOT NULL "
            "AND failure_reason IN ('payment_failure', 'deadline_expired')) OR "
            "(state IN ('collecting', 'succeeded') AND failure_reason IS NULL)",
            name="ck_confirmation_runs_failure_reason",
        ),
        sa.CheckConstraint(
            "(state IN ('succeeded', 'unsuccessful') AND settled_at IS NOT NULL AND settled_at >= started_at) OR "
            "(state IN ('collecting', 'compensating') AND settled_at IS NULL)",
            name="ck_confirmation_runs_settlement",
        ),
    )
    op.create_index(
        "uq_confirmation_runs_unsettled_activity", "confirmation_runs", ["activity_id"], unique=True,
        postgresql_where=sa.text("state IN ('collecting', 'compensating')"),
    )

    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("enrollment_id", sa.Uuid(), nullable=False),
        sa.Column("confirmation_run_id", sa.Uuid()),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["enrollment_id"], ["enrollments.id"], name="fk_payments_enrollment", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["confirmation_run_id"], ["confirmation_runs.id"], name="fk_payments_confirmation_run", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'collecting', 'stopping', 'stopped', 'succeeded', 'failed')",
            name="ck_payments_state",
        ),
        sa.CheckConstraint("sequence_no > 0", name="ck_payments_positive_sequence"),
        sa.CheckConstraint("amount_minor >= 0", name="ck_payments_nonnegative_amount"),
        sa.UniqueConstraint("confirmation_run_id", "enrollment_id", name="uq_payments_run_enrollment"),
        sa.UniqueConstraint("enrollment_id", "sequence_no", name="uq_payments_enrollment_sequence"),
    )
    op.create_index(
        "uq_payments_runless_enrollment", "payments", ["enrollment_id"], unique=True,
        postgresql_where=sa.text("confirmation_run_id IS NULL"),
    )

    op.create_table(
        "payment_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.SmallInteger(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatch_started_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("provider_reference", sa.Text()),
        sa.ForeignKeyConstraint(
            ["payment_id"], ["payments.id"], name="fk_payment_attempts_payment", ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "state IN ('ready', 'in_flight', 'succeeded', 'declined', 'suppressed')",
            name="ck_payment_attempts_state",
        ),
        sa.CheckConstraint("attempt_no IN (1, 2)", name="ck_payment_attempts_number"),
        sa.CheckConstraint(
            "(state = 'ready' AND dispatch_started_at IS NULL AND resolved_at IS NULL) OR "
            "(state = 'in_flight' AND dispatch_started_at IS NOT NULL AND resolved_at IS NULL) OR "
            "(state IN ('succeeded', 'declined') AND dispatch_started_at IS NOT NULL AND resolved_at IS NOT NULL) OR "
            "(state = 'suppressed' AND resolved_at IS NOT NULL)",
            name="ck_payment_attempts_lifecycle_timestamps",
        ),
        sa.CheckConstraint(
            "(dispatch_started_at IS NULL OR dispatch_started_at >= created_at) AND "
            "(resolved_at IS NULL OR resolved_at >= COALESCE(dispatch_started_at, created_at))",
            name="ck_payment_attempts_timestamp_order",
        ),
        sa.UniqueConstraint("payment_id", "attempt_no", name="uq_payment_attempts_payment_number"),
    )
    op.create_index(
        "uq_payment_attempts_successful_payment", "payment_attempts", ["payment_id"], unique=True,
        postgresql_where=sa.text("state = 'succeeded'"),
    )


def downgrade() -> None:
    op.drop_table("payment_attempts")
    op.drop_table("payments")
    op.drop_table("confirmation_runs")
