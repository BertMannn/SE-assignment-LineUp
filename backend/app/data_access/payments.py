from collections.abc import Sequence
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Uuid, and_, any_, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session, aliased

from .models import ConfirmationRun, Enrollment, Payment, PaymentAttempt, PaymentMethod


class InitialCharge(NamedTuple):
    payment: Payment
    attempt: PaymentAttempt
    run_state: str
    participation_state: str
    method_reference: str
    is_current: bool


def read_initial_charge(session: Session, activity_id: UUID, attempt_id: UUID) -> InitialCharge | None:
    newer_payment = aliased(Payment)
    newer_attempt = aliased(PaymentAttempt)
    has_newer_payment = select(newer_payment.id).where(
        newer_payment.enrollment_id == Payment.enrollment_id,
        newer_payment.sequence_no > Payment.sequence_no,
    ).exists()
    has_newer_attempt = select(newer_attempt.id).where(
        newer_attempt.payment_id == PaymentAttempt.payment_id,
        newer_attempt.attempt_no > PaymentAttempt.attempt_no,
    ).exists()
    statement = (
        select(
            Payment, PaymentAttempt, ConfirmationRun.state, Enrollment.participation_state,
            PaymentMethod.provider_reference, and_(~has_newer_payment, ~has_newer_attempt),
        )
        .join_from(PaymentAttempt, Payment, Payment.id == PaymentAttempt.payment_id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .join(ConfirmationRun, ConfirmationRun.id == Payment.confirmation_run_id)
        .join(PaymentMethod, and_(
            PaymentMethod.id == Enrollment.payment_method_id, PaymentMethod.player_id == Enrollment.player_id,
        ))
        .where(
            PaymentAttempt.id == attempt_id, Enrollment.activity_id == activity_id,
            ConfirmationRun.activity_id == activity_id,
        )
    )
    row = session.execute(statement).one_or_none()
    return InitialCharge(*row) if row is not None else None


def read_latest_payment_sequences(session: Session, enrollment_ids: Sequence[UUID]) -> dict[UUID, int]:
    cohort_ids = bindparam("cohort_ids", list(enrollment_ids), type_=ARRAY(Uuid()))
    statement = (
        select(Payment.enrollment_id, func.max(Payment.sequence_no))
        .where(Payment.enrollment_id == any_(cohort_ids))
        .group_by(Payment.enrollment_id)
    )
    return {enrollment_id: sequence for enrollment_id, sequence in session.execute(statement)}


def add_initial_collection(
    session: Session, payments: Sequence[Payment], attempts: Sequence[PaymentAttempt],
) -> None:
    session.add_all(sorted(payments, key=lambda payment: payment.id))
    session.flush()
    session.add_all(sorted(attempts, key=lambda attempt: attempt.id))
