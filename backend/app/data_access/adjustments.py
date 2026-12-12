from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Text, and_, literal_column, or_, select
from sqlalchemy.orm import Session

from .models import ConfirmationRun, Enrollment, Payment, PaymentAdjustment, PaymentAttempt


class CompensationCharge(NamedTuple):
    payment: Payment
    attempt: PaymentAttempt
    adjustment: PaymentAdjustment | None


def _compensation_charges():
    return (
        select(Payment, PaymentAttempt, PaymentAdjustment)
        .join(PaymentAttempt, PaymentAttempt.payment_id == Payment.id)
        .outerjoin(PaymentAdjustment, PaymentAdjustment.charge_attempt_id == PaymentAttempt.id)
        .order_by(Payment.id, PaymentAttempt.id)
    )


def read_compensation_charges(session: Session, run_id: UUID) -> list[CompensationCharge]:
    statement = _compensation_charges().where(Payment.confirmation_run_id == run_id)
    return [CompensationCharge(*row) for row in session.execute(statement)]


def read_cancellation_charges(session: Session, enrollment_id: UUID) -> list[CompensationCharge]:
    statement = (
        _compensation_charges()
        .outerjoin(ConfirmationRun, ConfirmationRun.id == Payment.confirmation_run_id)
        .where(
            Payment.enrollment_id == enrollment_id,
            or_(
                and_(
                    Payment.confirmation_run_id.is_(None), Payment.state.in_(("queued", "collecting")),
                    PaymentAttempt.state.in_(("ready", "in_flight")),
                ),
                and_(
                    PaymentAttempt.state == "succeeded", PaymentAdjustment.id.is_(None),
                    or_(Payment.confirmation_run_id.is_(None), ConfirmationRun.state == "succeeded"),
                ),
            ),
        )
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


def read_refund_work(session: Session, activity_id: UUID, adjustment_id: UUID) -> CompensationCharge | None:
    statement = (
        select(Payment, PaymentAttempt, PaymentAdjustment)
        .join_from(PaymentAdjustment, PaymentAttempt, PaymentAttempt.id == PaymentAdjustment.charge_attempt_id)
        .join(Payment, Payment.id == PaymentAttempt.payment_id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .where(
            PaymentAdjustment.id == adjustment_id, PaymentAdjustment.kind == "refund",
            Enrollment.activity_id == activity_id, Enrollment.participation_state == "cancelled_by_player",
        )
    )
    row = session.execute(statement).one_or_none()
    return CompensationCharge(*row) if row is not None else None


def add_adjustments(session: Session, adjustments: list[PaymentAdjustment]) -> None:
    session.add_all(sorted(adjustments, key=lambda adjustment: adjustment.id))


def read_adjustment_revision(session: Session, adjustment_id: UUID) -> str:
    # The PostgreSQL row version changes when a parked adjustment is explicitly resumed.
    statement = select(literal_column("payment_adjustments.xmin::text", type_=Text)).where(
        PaymentAdjustment.id == adjustment_id,
    )
    return session.execute(statement).scalar_one()
