from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from .models import Activity, ConfirmationRun, Enrollment, Payment, PaymentAdjustment, PaymentAttempt


RECOVERY_REQUESTED = "lineup_recovery_requested"


def request_recovery(session: Session) -> None:
    """Ask the runtime worker to wake if the transaction commits."""
    transaction = session.get_nested_transaction() or session.get_transaction()
    if transaction is None:
        raise RuntimeError("Recovery signal requires an active domain transaction")
    session.info.setdefault(RECOVERY_REQUESTED, set()).add(transaction)


class RecoveryWork(NamedTuple):
    id: UUID
    activity_id: UUID
    stopped: bool = False


def _batch(session: Session, statement: Select, identity, after: UUID | None, limit: int) -> list[RecoveryWork]:
    if after is not None:
        statement = statement.where(identity > after)
    return [RecoveryWork(*row) for row in session.execute(statement.order_by(identity).limit(limit))]


def read_due_activities(session: Session, after: UUID | None, limit: int) -> list[RecoveryWork]:
    # Earlier publication could release the court while leaving held enrollments behind.
    has_held_places = select(Enrollment.id).where(
        Enrollment.activity_id == Activity.id, Enrollment.participation_state == "holding_place",
    ).exists()
    statement = select(Activity.id, Activity.id).where(
        Activity.enrollment_deadline_at <= func.statement_timestamp(),
        or_(
            Activity.confirmation_state.in_(("pending", "payment_processing")),
            and_(Activity.confirmation_state == "cancelled", has_held_places),
        ),
    )
    return _batch(session, statement, Activity.id, after, limit)


def read_due_runs(session: Session, after: UUID | None, limit: int) -> list[RecoveryWork]:
    statement = (
        select(ConfirmationRun.id, ConfirmationRun.activity_id)
        .join(Activity, Activity.id == ConfirmationRun.activity_id)
        .where(or_(
            ConfirmationRun.state == "compensating",
            and_(ConfirmationRun.state == "collecting", Activity.confirmation_state == "cancelled"),
        ))
    )
    return _batch(session, statement, ConfirmationRun.id, after, limit)


def read_recoverable_charges(session: Session, after: UUID | None, limit: int) -> list[RecoveryWork]:
    initial = Payment.confirmation_run_id.is_not(None)
    stopped_initial = and_(
        initial,
        or_(
            ConfirmationRun.state == "compensating", Activity.confirmation_state == "cancelled",
            Activity.enrollment_deadline_at <= func.statement_timestamp(),
            Payment.state == "stopping", Enrollment.participation_state != "holding_place",
        ),
    )
    stopped_late = and_(
        ~initial, Enrollment.participation_state == "cancelled_by_player", Payment.state == "stopping",
    )
    stopped = or_(stopped_initial, stopped_late)
    statement = (
        select(PaymentAttempt.id, Activity.id, stopped)
        .join_from(PaymentAttempt, Payment, Payment.id == PaymentAttempt.payment_id)
        .outerjoin(ConfirmationRun, ConfirmationRun.id == Payment.confirmation_run_id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .join(Activity, Activity.id == Enrollment.activity_id)
        .where(
            or_(
                and_(
                    ConfirmationRun.activity_id == Activity.id,
                    ConfirmationRun.state.in_(("collecting", "compensating")),
                    Payment.state.in_(("queued", "collecting", "stopping")),
                ),
                and_(
                    ~initial, Activity.confirmation_state == "confirmed",
                    or_(
                        stopped_late,
                        and_(Enrollment.participation_state == "holding_place", Payment.state.in_(("queued", "collecting"))),
                    ),
                ),
            ),
            or_(PaymentAttempt.state == "in_flight", and_(PaymentAttempt.state == "ready", ~stopped)),
        )
    )
    return _batch(session, statement, PaymentAttempt.id, after, limit)


def read_recoverable_reversals(session: Session, after: UUID | None, limit: int) -> list[RecoveryWork]:
    statement = (
        select(PaymentAdjustment.id, ConfirmationRun.activity_id)
        .join(PaymentAttempt, PaymentAttempt.id == PaymentAdjustment.charge_attempt_id)
        .join(Payment, Payment.id == PaymentAttempt.payment_id)
        .join(ConfirmationRun, ConfirmationRun.id == Payment.confirmation_run_id)
        .where(
            ConfirmationRun.state == "compensating", PaymentAdjustment.kind == "reversal",
            PaymentAdjustment.state.in_(("requested", "resolving")),
        )
    )
    return _batch(session, statement, PaymentAdjustment.id, after, limit)


def read_recoverable_refunds(session: Session, after: UUID | None, limit: int) -> list[RecoveryWork]:
    statement = (
        select(PaymentAdjustment.id, Enrollment.activity_id)
        .join(PaymentAttempt, PaymentAttempt.id == PaymentAdjustment.charge_attempt_id)
        .join(Payment, Payment.id == PaymentAttempt.payment_id)
        .join(Enrollment, Enrollment.id == Payment.enrollment_id)
        .where(
            Enrollment.participation_state == "cancelled_by_player", PaymentAdjustment.kind == "refund",
            PaymentAdjustment.state.in_(("requested", "resolving")),
        )
    )
    return _batch(session, statement, PaymentAdjustment.id, after, limit)
