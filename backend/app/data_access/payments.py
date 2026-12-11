from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Uuid, any_, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from .models import Payment, PaymentAttempt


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
