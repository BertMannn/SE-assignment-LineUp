import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import close_expired_activity, lock_activity_for_enrollment, reopen_after_compensation
from app.data_access.activities import database_clock
from app.data_access.adjustments import (
    CompensationCharge, read_adjustment_revision, read_compensation_charges, read_refund_work, read_reversal_work,
)
from app.data_access.enrollments import count_held_places, read_held_enrollments
from app.data_access.models import Activity, ConfirmationRun
from app.data_access.notifications import record_notifications
from app.data_access.payments import read_confirmation_cohort
from app.modules.payment import (
    AdjustmentErrorCode, AdjustmentKind, AdjustmentRequest, AdjustmentResult, AdjustmentStateRejected, Payment,
    request_adjustments, stop_collection,
)


logger = logging.getLogger(__name__)


def release_expired_places(session: Session, activity: Activity, checked_at: datetime) -> None:
    held = read_held_enrollments(session, activity.id)
    previous_state = activity.confirmation_state
    close_expired_activity(activity)
    if previous_state != activity.confirmation_state:
        record_notifications(session, (enrollment.id for enrollment in held), "activity_cancelled", checked_at)
    for enrollment in held:
        enrollment.participation_state = "cancelled_by_activity"
        enrollment.ended_at = checked_at


def advance_compensation(
    session: Session, activity: Activity, run: ConfirmationRun, *, expiry_checked_at: datetime | None = None,
) -> None:
    """Prepare or settle an unfinished initial run under its Activity lock."""
    if run.state not in {"collecting", "compensating"} or activity.confirmation_state not in {
        "payment_processing", "cancelled",
    }:
        return
    cohort = read_confirmation_cohort(session, run.id)
    if len(cohort) != activity.minimum_participants or any(member.enrollment.activity_id != activity.id for member in cohort):
        raise AdjustmentStateRejected("Compensation requires the exact confirmation cohort")
    charges = read_compensation_charges(session, run.id)
    held_count = count_held_places(session, activity.id)
    checked_at = expiry_checked_at if expiry_checked_at is not None else database_clock(session)
    expired = (
        activity.confirmation_state == "cancelled" or run.failure_reason == "deadline_expired"
        or checked_at >= activity.enrollment_deadline_at
    )
    if run.state == "collecting":
        if not expired:
            return
        run.state = "compensating"
        run.failure_reason = "deadline_expired"
    if expired:
        release_expired_places(session, activity, checked_at)
        stop_collection(charges, checked_at)

    request_adjustments(session, charges, checked_at, kind="reversal")

    if {charge.payment.id for charge in charges} != {member.payment.id for member in cohort}:
        return
    if any(member.payment.state not in {"succeeded", "failed", "stopped"} for member in cohort):
        return
    if {charge.payment.id for charge in charges if charge.attempt.state == "succeeded"} != {
        member.payment.id for member in cohort if member.payment.state == "succeeded"
    }:
        return
    if any(charge.attempt.state in {"ready", "in_flight"} for charge in charges):
        return
    if any(
        charge.attempt.state == "succeeded" and (
            charge.adjustment is None or charge.adjustment.kind != "reversal" or charge.adjustment.state != "succeeded"
        )
        for charge in charges
    ):
        return
    if not expired:
        if held_count >= activity.minimum_participants:
            return
        reopen_after_compensation(activity)
    run.state = "unsuccessful"
    run.settled_at = checked_at


def _read_adjustment(
    session: Session, activity_id: UUID, adjustment_id: UUID, kind: AdjustmentKind, *, preparing: bool,
) -> tuple[CompensationCharge, ConfirmationRun | None]:
    activity = lock_activity_for_enrollment(session, activity_id)
    if kind == "refund":
        charge = read_refund_work(session, activity_id, adjustment_id) if (
            activity is not None and activity.confirmation_state == "confirmed"
        ) else None
        if charge is None:
            raise AdjustmentStateRejected("Refund is outside an accepted player cancellation")
        return charge, None

    if activity is None or (preparing and activity.confirmation_state not in {"payment_processing", "cancelled"}):
        raise AdjustmentStateRejected("Reversal activity is unavailable")
    work = read_reversal_work(session, activity_id, adjustment_id)
    if work is None or work.run.state not in {"compensating", "unsuccessful"}:
        raise AdjustmentStateRejected("Reversal is outside a compensation run")
    if work.run.state == "unsuccessful" and (
        preparing or work.charge.adjustment is None or work.charge.adjustment.state != "succeeded"
    ):
        raise AdjustmentStateRejected("Settled run cannot accept a new reversal outcome")
    return work.charge, work.run


class EnrollmentCompensation:
    def __init__(self, sessions: sessionmaker[Session], payment: Payment) -> None:
        self._sessions = sessions
        self._payment = payment

    def advance_run(self, activity_id: UUID, run_id: UUID) -> None:
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            run = session.get(ConfirmationRun, run_id) if activity is not None else None
            if activity is not None and run is not None and run.activity_id == activity_id:
                advance_compensation(session, activity, run)

    def reverse(self, activity_id: UUID, adjustment_id: UUID, *, resume: bool = False) -> None:
        self._dispatch(activity_id, adjustment_id, "reversal", resume=resume)

    def refund(self, activity_id: UUID, adjustment_id: UUID, *, resume: bool = False) -> None:
        self._dispatch(activity_id, adjustment_id, "refund", resume=resume)

    def _dispatch(self, activity_id: UUID, adjustment_id: UUID, kind: AdjustmentKind, *, resume: bool) -> None:
        with self._sessions.begin() as session:
            charge, _ = _read_adjustment(session, activity_id, adjustment_id, kind, preparing=True)
            request = self._payment.prepare_adjustment(charge, kind, resume=resume)
            session.flush()
            revision = read_adjustment_revision(session, adjustment_id)
        result = self._payment.execute_adjustment(request)
        self.apply_outcome(activity_id, adjustment_id, request, result, preparation_revision=revision)

    def apply_outcome(
        self, activity_id: UUID, adjustment_id: UUID, request: AdjustmentRequest,
        result: AdjustmentResult | AdjustmentErrorCode, *, preparation_revision: str | None = None,
    ) -> None:
        with self._sessions.begin() as session:
            charge, run = _read_adjustment(session, activity_id, adjustment_id, request.kind, preparing=False)
            adjustment = charge.adjustment
            if not isinstance(result, AdjustmentResult) and adjustment is not None and adjustment.state == "resolving":
                if preparation_revision is None:
                    raise AdjustmentStateRejected("Adjustment failure requires its preparation revision")
                if preparation_revision != read_adjustment_revision(session, adjustment_id):
                    return
            changed = self._payment.apply_adjustment_outcome(charge, request, result, database_clock(session))
            if changed and run is not None:
                advance_compensation(session, session.get_one(Activity, activity_id), run)
        if changed and not isinstance(result, AdjustmentResult):
            logger.warning("Payment %s needs attention (code=%s)", request.kind, result)
