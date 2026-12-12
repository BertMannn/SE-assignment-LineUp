from collections.abc import Sequence
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Uuid, and_, any_, bindparam, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session, aliased

from .models import ConfirmationRun, Enrollment, Payment, PaymentAttempt, PaymentMethod


class ChargeContext(NamedTuple):
    payment: Payment
    attempt: PaymentAttempt
    run: ConfirmationRun | None
    enrollment: Enrollment
    method_reference: str
    is_current: bool
    original_declined: bool


def read_charge(session: Session, activity_id: UUID, attempt_id: UUID) -> ChargeContext | None:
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
    original_attempt = aliased(PaymentAttempt)
    original_declined = select(original_attempt.id).where(
        original_attempt.payment_id == PaymentAttempt.payment_id,
        original_attempt.attempt_no == 1, original_attempt.state == "declined",
    ).exists()
    statement = (
        select(
            Payment, PaymentAttempt, ConfirmationRun, Enrollment, PaymentMethod.provider_reference,
            and_(~has_newer_payment, ~has_newer_attempt), original_declined,
        )
        .join_from(PaymentAttempt, Payment, Payment.id == PaymentAttempt.payment_id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .outerjoin(ConfirmationRun, ConfirmationRun.id == Payment.confirmation_run_id)
        .join(PaymentMethod, and_(
            PaymentMethod.id == Enrollment.payment_method_id, PaymentMethod.player_id == Enrollment.player_id,
        ))
        .where(
            PaymentAttempt.id == attempt_id, Enrollment.activity_id == activity_id,
            or_(Payment.confirmation_run_id.is_(None), ConfirmationRun.activity_id == activity_id),
        )
    )
    row = session.execute(statement).one_or_none()
    return ChargeContext(*row) if row is not None else None


class CohortMember(NamedTuple):
    payment: Payment
    enrollment: Enrollment
    successful_attempt_id: UUID | None


def read_confirmation_cohort(session: Session, run_id: UUID) -> list[CohortMember]:
    statement = (
        select(Payment, Enrollment, PaymentAttempt.id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .outerjoin(PaymentAttempt, and_(
            PaymentAttempt.payment_id == Payment.id, PaymentAttempt.state == "succeeded",
            PaymentAttempt.provider_reference != "",
        ))
        .where(Payment.confirmation_run_id == run_id)
        .order_by(Payment.id)
    )
    return [CohortMember(*row) for row in session.execute(statement)]


def add_payment_attempt(session: Session, attempt: PaymentAttempt) -> None:
    session.add(attempt)


def read_latest_payment_sequences(session: Session, enrollment_ids: Sequence[UUID]) -> dict[UUID, int]:
    cohort_ids = bindparam("cohort_ids", list(enrollment_ids), type_=ARRAY(Uuid()))
    statement = (
        select(Payment.enrollment_id, func.max(Payment.sequence_no))
        .where(Payment.enrollment_id == any_(cohort_ids))
        .group_by(Payment.enrollment_id)
    )
    return {enrollment_id: sequence for enrollment_id, sequence in session.execute(statement)}


def add_charge_workflows(
    session: Session, payments: Sequence[Payment], attempts: Sequence[PaymentAttempt],
) -> None:
    session.add_all(sorted(payments, key=lambda payment: payment.id))
    session.flush()
    session.add_all(sorted(attempts, key=lambda attempt: attempt.id))
