import logging
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import close_expired_confirmation, lock_activity_for_enrollment, reopen_after_compensation
from app.data_access.activities import database_clock
from app.data_access.adjustments import read_adjustment_revision, read_compensation_charges, read_reversal_work
from app.data_access.enrollments import count_held_places
from app.data_access.models import Activity, ConfirmationRun
from app.data_access.payments import read_confirmation_cohort
from app.modules.payment import (
    AdjustmentErrorCode, AdjustmentRequest, AdjustmentResult, AdjustmentStateRejected, Payment,
    request_reversals, stop_cohort_charges,
)


logger = logging.getLogger(__name__)


def advance_compensation(session: Session, activity: Activity, run: ConfirmationRun) -> None:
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
    checked_at = database_clock(session)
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
        close_expired_confirmation(activity)
        stop_cohort_charges(charges, checked_at)
        for member in cohort:
            enrollment = member.enrollment
            if enrollment.participation_state == "holding_place":
                enrollment.participation_state = "cancelled_by_activity"
                enrollment.ended_at = checked_at

    request_reversals(session, charges, checked_at)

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
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            if activity is None or activity.confirmation_state not in {"payment_processing", "cancelled"}:
                raise AdjustmentStateRejected("Reversal activity is unavailable")
            work = read_reversal_work(session, activity_id, adjustment_id)
            if work is None or work.run.state != "compensating":
                raise AdjustmentStateRejected("Reversal is outside an active compensation run")
            request = self._payment.prepare_reversal(work.charge, resume=resume)
            session.flush()
            revision = read_adjustment_revision(session, adjustment_id)
        result = self._payment.execute_reversal(request)
        self.apply_outcome(activity_id, adjustment_id, request, result, preparation_revision=revision)

    def apply_outcome(
        self, activity_id: UUID, adjustment_id: UUID, request: AdjustmentRequest,
        result: AdjustmentResult | AdjustmentErrorCode, *, preparation_revision: str | None = None,
    ) -> None:
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            if activity is None:
                raise AdjustmentStateRejected("Reversal activity is unavailable")
            work = read_reversal_work(session, activity_id, adjustment_id)
            if work is None or work.run.state not in {"compensating", "unsuccessful"}:
                raise AdjustmentStateRejected("Reversal is outside a compensation run")
            if work.run.state == "unsuccessful" and (
                work.charge.adjustment is None or work.charge.adjustment.state != "succeeded"
            ):
                raise AdjustmentStateRejected("Settled run cannot accept a new reversal outcome")
            adjustment = work.charge.adjustment
            if not isinstance(result, AdjustmentResult) and adjustment is not None and adjustment.state == "resolving":
                if preparation_revision is None:
                    raise AdjustmentStateRejected("Reversal failure requires its preparation revision")
                if preparation_revision != read_adjustment_revision(session, adjustment_id):
                    return
            changed = self._payment.apply_reversal_outcome(work.charge, request, result, database_clock(session))
            if changed:
                advance_compensation(session, activity, work.run)
        if changed and not isinstance(result, AdjustmentResult):
            logger.warning("Payment reversal needs attention (code=%s)", result)
