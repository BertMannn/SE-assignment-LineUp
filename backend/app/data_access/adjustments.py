from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Text, literal_column, select
from sqlalchemy.orm import Session

from .models import ConfirmationRun, Enrollment, Payment, PaymentAdjustment, PaymentAttempt


class CompensationCharge(NamedTuple):
    payment: Payment
    attempt: PaymentAttempt
    adjustment: PaymentAdjustment | None


def read_compensation_charges(session: Session, run_id: UUID) -> list[CompensationCharge]:
    statement = (
        select(Payment, PaymentAttempt, PaymentAdjustment)
        .join(PaymentAttempt, PaymentAttempt.payment_id == Payment.id)
        .outerjoin(PaymentAdjustment, PaymentAdjustment.charge_attempt_id == PaymentAttempt.id)
        .where(Payment.confirmation_run_id == run_id)
        .order_by(Payment.id, PaymentAttempt.id)
    )
    return [CompensationCharge(*row) for row in session.execute(statement)]


class ReversalWork(NamedTuple):
    run: ConfirmationRun
    charge: CompensationCharge


def read_reversal_work(session: Session, activity_id: UUID, adjustment_id: UUID) -> ReversalWork | None:
    statement = (
        select(ConfirmationRun, Payment, PaymentAttempt, PaymentAdjustment)
        .join_from(PaymentAdjustment, PaymentAttempt, PaymentAttempt.id == PaymentAdjustment.charge_attempt_id)
        .join(Payment, Payment.id == PaymentAttempt.payment_id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .join(ConfirmationRun, ConfirmationRun.id == Payment.confirmation_run_id)
        .where(
            PaymentAdjustment.id == adjustment_id, PaymentAdjustment.kind == "reversal",
            Enrollment.activity_id == activity_id, ConfirmationRun.activity_id == activity_id,
        )
    )
    row = session.execute(statement).one_or_none()
    return ReversalWork(row[0], CompensationCharge(*row[1:])) if row is not None else None


def add_adjustments(session: Session, adjustments: list[PaymentAdjustment]) -> None:
    session.add_all(sorted(adjustments, key=lambda adjustment: adjustment.id))


def read_adjustment_revision(session: Session, adjustment_id: UUID) -> str:
    # The PostgreSQL row version changes when a parked reversal is explicitly resumed.
    statement = select(literal_column("payment_adjustments.xmin::text", type_=Text)).where(
        PaymentAdjustment.id == adjustment_id,
    )
    return session.execute(statement).scalar_one()
