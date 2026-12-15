from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, SmallInteger, Text,
    UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .database import metadata


# Unicode White_Space, fixed explicitly so trimming does not depend on the database locale.
_EMAIL_WHITESPACE = (
    r"U&'\0009\000A\000B\000C\000D\0020\0085\00A0\1680\2000\2001\2002"
    r"\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'"
)


def _normalized_email_sql(expression: str) -> str:
    return (
        f"pg_catalog.lower(pg_catalog.btrim({expression}, {_EMAIL_WHITESPACE}) "
        'COLLATE pg_catalog.pg_unicode_fast) COLLATE pg_catalog."C"'
    )


_NORMALIZE_EMAIL = text(f"SELECT {_normalized_email_sql(':email')}")


def normalize_email(session: Session, email: str) -> str:
    return session.execute(_NORMALIZE_EMAIL, {"email": email}).scalar_one()


class Base(DeclarativeBase):
    metadata = metadata


class Venue(Base):
    __tablename__ = "venues"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text)
    contact_information: Mapped[str | None] = mapped_column(Text)
    supported_sports: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint(
            f"email = {_normalized_email_sql('email')}", name="ck_users_email_normalized"
        ),
        CheckConstraint(
            "(role = 'player' AND authorized_venue_id IS NULL) OR "
            "(role = 'venue_manager' AND authorized_venue_id IS NOT NULL)",
            name="ck_users_role_venue",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text(collation="C"))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    authorized_venue_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("venues.id", name="fk_users_authorized_venue", ondelete="RESTRICT")
    )


class Court(Base):
    __tablename__ = "courts"
    __table_args__ = (
        CheckConstraint("kind IN ('court', 'field')", name="ck_courts_kind"),
        CheckConstraint("participant_capacity > 0", name="ck_courts_positive_capacity"),
        Index("ix_courts_venue_id", "venue_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    venue_id: Mapped[UUID] = mapped_column(
        ForeignKey("venues.id", name="fk_courts_venue", ondelete="RESTRICT")
    )
    label: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    sport_type: Mapped[str | None] = mapped_column(Text)
    participant_capacity: Mapped[int | None] = mapped_column(Integer)


class Activity(Base):
    __tablename__ = "activities"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    court_id: Mapped[UUID] = mapped_column(
        ForeignKey("courts.id", name="fk_activities_court", ondelete="RESTRICT")
    )
    sport: Mapped[str] = mapped_column(Text)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enrollment_deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancellation_deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    minimum_participants: Mapped[int] = mapped_column(Integer)
    maximum_participants: Mapped[int] = mapped_column(Integer)
    price_minor: Mapped[int] = mapped_column(BigInteger)
    confirmation_state: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("minimum_participants > 0", name="ck_activities_positive_minimum"),
        CheckConstraint("maximum_participants > 0", name="ck_activities_positive_maximum"),
        CheckConstraint(
            "minimum_participants <= maximum_participants", name="ck_activities_participant_limits"
        ),
        CheckConstraint("starts_at < ends_at", name="ck_activities_start_before_end"),
        CheckConstraint(
            "enrollment_deadline_at <= starts_at", name="ck_activities_enrollment_deadline"
        ),
        CheckConstraint(
            "cancellation_deadline_at <= starts_at", name="ck_activities_cancellation_deadline"
        ),
        CheckConstraint("price_minor >= 0", name="ck_activities_nonnegative_price"),
        CheckConstraint(
            "confirmation_state IN ('pending', 'payment_processing', 'confirmed', 'cancelled')",
            name="ck_activities_confirmation_state",
        ),
        ExcludeConstraint(
            ("court_id", "="),
            (func.tstzrange(starts_at, ends_at, "[)"), "&&"),
            name="ex_activities_court_schedule",
            where=text("confirmation_state <> 'cancelled'"),
            using="gist",
        ),
        Index("ix_activities_sport_starts_at", "sport", "starts_at"),
        Index(
            "ix_activities_unconfirmed_enrollment_deadline",
            "enrollment_deadline_at",
            postgresql_where=text("confirmation_state IN ('pending', 'payment_processing')"),
        ),
    )


class PaymentMethod(Base):
    __tablename__ = "payment_methods"
    __table_args__ = (
        UniqueConstraint("provider_reference", name="uq_payment_methods_provider_reference"),
        UniqueConstraint("id", "player_id", name="uq_payment_methods_id_player_id"),
        Index("ix_payment_methods_player_id", "player_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_payment_methods_player", ondelete="RESTRICT")
    )
    provider_reference: Mapped[str] = mapped_column(Text)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Enrollment(Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["payment_method_id", "player_id"], ["payment_methods.id", "payment_methods.player_id"],
            name="fk_enrollments_payment_method_owner", ondelete="RESTRICT",
        ),
        CheckConstraint(
            "participation_state IN ('holding_place', 'cancelled_by_player', "
            "'removed_for_payment_failure', 'cancelled_by_activity')",
            name="ck_enrollments_participation_state",
        ),
        CheckConstraint(
            "(participation_state = 'holding_place' AND ended_at IS NULL) OR "
            "(participation_state <> 'holding_place' AND ended_at IS NOT NULL AND ended_at >= accepted_at)",
            name="ck_enrollments_participation_timestamps",
        ),
        Index(
            "uq_enrollments_held_activity_player", "activity_id", "player_id",
            unique=True, postgresql_where=text("participation_state = 'holding_place'"),
        ),
        Index("ix_enrollments_player_accepted_at", "player_id", "accepted_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    activity_id: Mapped[UUID] = mapped_column(
        ForeignKey("activities.id", name="fk_enrollments_activity", ondelete="RESTRICT")
    )
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_enrollments_player", ondelete="RESTRICT")
    )
    payment_method_id: Mapped[UUID]
    participation_state: Mapped[str] = mapped_column(Text)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "type IN ('activity_confirmed', 'activity_cancelled', 'payment_failed')",
            name="ck_notifications_type",
        ),
        UniqueConstraint("enrollment_id", "type", name="uq_notifications_enrollment_type"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    enrollment_id: Mapped[UUID] = mapped_column(ForeignKey("enrollments.id"))
    type: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ConfirmationRun(Base):
    __tablename__ = "confirmation_runs"
    __table_args__ = (
        CheckConstraint(
            "state IN ('collecting', 'compensating', 'succeeded', 'unsuccessful')",
            name="ck_confirmation_runs_state",
        ),
        CheckConstraint(
            "(state IN ('compensating', 'unsuccessful') AND failure_reason IS NOT NULL "
            "AND failure_reason IN ('payment_failure', 'deadline_expired')) OR "
            "(state IN ('collecting', 'succeeded') AND failure_reason IS NULL)",
            name="ck_confirmation_runs_failure_reason",
        ),
        CheckConstraint(
            "(state IN ('succeeded', 'unsuccessful') AND settled_at IS NOT NULL AND settled_at >= started_at) OR "
            "(state IN ('collecting', 'compensating') AND settled_at IS NULL)",
            name="ck_confirmation_runs_settlement",
        ),
        Index(
            "uq_confirmation_runs_unsettled_activity", "activity_id", unique=True,
            postgresql_where=text("state IN ('collecting', 'compensating')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    activity_id: Mapped[UUID] = mapped_column(
        ForeignKey("activities.id", name="fk_confirmation_runs_activity", ondelete="RESTRICT")
    )
    state: Mapped[str] = mapped_column(Text)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "state IN ('queued', 'collecting', 'stopping', 'stopped', 'succeeded', 'failed')",
            name="ck_payments_state",
        ),
        CheckConstraint("sequence_no > 0", name="ck_payments_positive_sequence"),
        CheckConstraint("amount_minor >= 0", name="ck_payments_nonnegative_amount"),
        UniqueConstraint("confirmation_run_id", "enrollment_id", name="uq_payments_run_enrollment"),
        UniqueConstraint("enrollment_id", "sequence_no", name="uq_payments_enrollment_sequence"),
        Index(
            "uq_payments_runless_enrollment", "enrollment_id", unique=True,
            postgresql_where=text("confirmation_run_id IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    enrollment_id: Mapped[UUID] = mapped_column(
        ForeignKey("enrollments.id", name="fk_payments_enrollment", ondelete="RESTRICT")
    )
    confirmation_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("confirmation_runs.id", name="fk_payments_confirmation_run", ondelete="RESTRICT")
    )
    sequence_no: Mapped[int] = mapped_column(Integer)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PaymentAttempt(Base):
    __tablename__ = "payment_attempts"
    __table_args__ = (
        CheckConstraint(
            "state IN ('ready', 'in_flight', 'succeeded', 'declined', 'suppressed')",
            name="ck_payment_attempts_state",
        ),
        CheckConstraint("attempt_no IN (1, 2)", name="ck_payment_attempts_number"),
        CheckConstraint(
            "(state = 'ready' AND dispatch_started_at IS NULL AND resolved_at IS NULL) OR "
            "(state = 'in_flight' AND dispatch_started_at IS NOT NULL AND resolved_at IS NULL) OR "
            "(state IN ('succeeded', 'declined') AND dispatch_started_at IS NOT NULL AND resolved_at IS NOT NULL) OR "
            "(state = 'suppressed' AND resolved_at IS NOT NULL)",
            name="ck_payment_attempts_lifecycle_timestamps",
        ),
        CheckConstraint(
            "(dispatch_started_at IS NULL OR dispatch_started_at >= created_at) AND "
            "(resolved_at IS NULL OR resolved_at >= COALESCE(dispatch_started_at, created_at))",
            name="ck_payment_attempts_timestamp_order",
        ),
        UniqueConstraint("payment_id", "attempt_no", name="uq_payment_attempts_payment_number"),
        Index(
            "uq_payment_attempts_successful_payment", "payment_id", unique=True,
            postgresql_where=text("state = 'succeeded'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    payment_id: Mapped[UUID] = mapped_column(
        ForeignKey("payments.id", name="fk_payment_attempts_payment", ondelete="RESTRICT")
    )
    attempt_no: Mapped[int] = mapped_column(SmallInteger)
    state: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatch_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_reference: Mapped[str | None] = mapped_column(Text)


class PaymentAdjustment(Base):
    __tablename__ = "payment_adjustments"
    __table_args__ = (
        UniqueConstraint("charge_attempt_id", name="uq_payment_adjustments_charge_attempt"),
        CheckConstraint("kind IN ('refund', 'reversal')", name="ck_payment_adjustments_kind"),
        CheckConstraint(
            "state IN ('requested', 'resolving', 'succeeded', 'needs_attention')",
            name="ck_payment_adjustments_state",
        ),
        CheckConstraint(
            "(state = 'succeeded' AND completed_at IS NOT NULL AND completed_at >= requested_at "
            "AND provider_reference IS NOT NULL AND provider_reference <> '') OR "
            "(state <> 'succeeded' AND completed_at IS NULL AND provider_reference IS NULL)",
            name="ck_payment_adjustments_completion",
        ),
        CheckConstraint(
            "(state = 'needs_attention' AND last_error_code IS NOT NULL "
            "AND last_error_code ~ '^[a-z][a-z0-9_]{0,63}$') OR "
            "(state <> 'needs_attention' AND last_error_code IS NULL)",
            name="ck_payment_adjustments_error_code",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    charge_attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "payment_attempts.id", name="fk_payment_adjustments_charge_attempt", ondelete="RESTRICT",
        )
    )
    kind: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_reference: Mapped[str | None] = mapped_column(Text)
    last_error_code: Mapped[str | None] = mapped_column(Text)


class SimProviderOperation(Base):
    __tablename__ = "sim_provider_operations"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('charge', 'refund', 'reversal')", name="ck_sim_provider_operations_kind",
        ),
        CheckConstraint("amount_minor >= 0", name="ck_sim_provider_operations_amount"),
        CheckConstraint(
            "(kind = 'charge' AND method_reference IS NOT NULL AND target_charge_key IS NULL) OR "
            "(kind IN ('refund', 'reversal') AND method_reference IS NULL AND target_charge_key IS NOT NULL)",
            name="ck_sim_provider_operations_payload",
        ),
        CheckConstraint(
            "outcome = 'succeeded' OR (kind = 'charge' AND outcome IN ('declined', 'suppressed'))",
            name="ck_sim_provider_operations_outcome",
        ),
        Index(
            "uq_sim_provider_operations_successful_adjustment", "target_charge_key", unique=True,
            postgresql_where=text("target_charge_key IS NOT NULL AND outcome = 'succeeded'"),
        ),
    )

    operation_key: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    method_reference: Mapped[str | None] = mapped_column(Text)
    target_charge_key: Mapped[str | None] = mapped_column(
        ForeignKey(
            "sim_provider_operations.operation_key",
            name="fk_sim_provider_operations_target", ondelete="RESTRICT",
        )
    )
    outcome: Mapped[str] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
