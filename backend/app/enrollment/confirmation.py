from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import confirm_activity, lock_activity_for_enrollment
from app.data_access.activities import database_clock
from app.data_access.adjustments import CompensationCharge, read_compensation_charges
from app.data_access.notifications import record_notifications
from app.data_access.payments import ChargeContext, read_charge, read_confirmation_cohort
from app.data_access.recovery import request_recovery
from app.modules.payment import ChargeOutcomeRejected, ChargeResult, Payment, request_adjustments

from .charge_dispatch import EnrollmentChargeDispatch
from .compensation import advance_compensation


class EnrollmentConfirmation:
    def __init__(self, sessions: sessionmaker[Session], payment: Payment) -> None:
        self._sessions = sessions
        self._payment = payment
        self._dispatch = EnrollmentChargeDispatch(sessions, payment)

    def collect(self, activity_id: UUID, attempt_id: UUID) -> ChargeResult:
        """Drive an enrollment's collection, including its authorized immediate retry."""
        result = self._dispatch.dispatch(activity_id, attempt_id)
        additional_id = self.apply_outcome(activity_id, attempt_id, result)
        if additional_id is None:
            return result
        result = self._dispatch.dispatch(activity_id, additional_id)
        self.apply_outcome(activity_id, additional_id, result)
        return result

    def resolve_stopped(self, activity_id: UUID, attempt_id: UUID) -> ChargeResult:
        result = self._dispatch.resolve_stopped(activity_id, attempt_id)
        self.apply_outcome(activity_id, attempt_id, result)
        return result

    def apply_outcome(self, activity_id: UUID, attempt_id: UUID, result: ChargeResult) -> UUID | None:
        """Apply one definitive result in a fresh transaction, without calling the provider."""
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            if activity is None:
                raise ChargeOutcomeRejected("Outcome activity is unavailable")
            charge = read_charge(session, activity_id, attempt_id)
            if charge is None:
                raise ChargeOutcomeRejected("Outcome is outside this activity")
            if not self._payment.is_new_outcome(charge, result):
                return None

            run = charge.run
            if run is None:
                collecting = charge.enrollment.participation_state == "holding_place" and charge.payment.state == "collecting"
                stopped = (
                    charge.enrollment.participation_state == "cancelled_by_player" and charge.payment.state == "stopping"
                )
                if activity.confirmation_state != "confirmed" or (
                    not collecting and not stopped
                ):
                    raise ChargeOutcomeRejected("Outcome is incompatible with late-join collection")
                checked_at = database_clock(session)
                additional_id = self._apply_collection_outcome(
                    session, charge, result, collection_authorized=collecting, checked_at=checked_at,
                )
                if stopped and result.outcome == "succeeded":
                    request_adjustments(
                        session, [CompensationCharge(charge.payment, charge.attempt, None)], checked_at, kind="refund",
                    )
                    request_recovery(session)
                return additional_id

            if activity.confirmation_state not in {"payment_processing", "cancelled"} or run.state not in {
                "collecting", "compensating",
            }:
                raise ChargeOutcomeRejected("Outcome is incompatible with initial confirmation")
            cohort = read_confirmation_cohort(session, run.id)
            if len(cohort) != activity.minimum_participants or any(
                member.enrollment.activity_id != activity_id for member in cohort
            ):
                raise ChargeOutcomeRejected("Outcome requires an exact same-activity confirmation cohort")

            checked_at = database_clock(session)
            expired = activity.confirmation_state == "cancelled" or checked_at >= activity.enrollment_deadline_at
            collection_authorized = run.state == "collecting" and not expired
            if collection_authorized and (
                charge.enrollment.participation_state != "holding_place" or charge.payment.state != "collecting"
            ):
                raise ChargeOutcomeRejected("Outcome is incompatible with active collection")
            additional_id = self._apply_collection_outcome(
                session, charge, result, checked_at=checked_at, collection_authorized=collection_authorized,
            )

            if expired:
                advance_compensation(session, activity, run, expiry_checked_at=checked_at)
                request_recovery(session)
                return None

            if run.state == "collecting":
                if all(member.payment.state in {"succeeded", "failed"} for member in cohort):
                    # The cohort includes the same ORM objects as the result just applied.
                    if any(member.payment.state == "failed" for member in cohort):
                        run.state = "compensating"
                        run.failure_reason = "payment_failure"
                    else:
                        if any(
                            member.enrollment.participation_state != "holding_place"
                            or (member.payment.id != charge.payment.id and member.successful_attempt_id is None)
                            for member in cohort
                        ):
                            raise ChargeOutcomeRejected("Confirmation requires a successful charge for every held member")
                        confirm_activity(activity)
                        run.state = "succeeded"
                        run.settled_at = checked_at
                        record_notifications(
                            session, (member.enrollment.id for member in cohort), "activity_confirmed", checked_at,
                        )
            if run.state == "compensating":
                request_adjustments(session, read_compensation_charges(session, run.id), checked_at, kind="reversal")
                request_recovery(session)
            return additional_id

    def _apply_collection_outcome(
        self, session: Session, charge: ChargeContext, result: ChargeResult, *,
        collection_authorized: bool, checked_at: datetime,
    ) -> UUID | None:
        additional_id = self._payment.apply_charge_outcome(
            session, charge, result, checked_at=checked_at, collection_authorized=collection_authorized,
        )
        if charge.payment.state == "failed" and charge.enrollment.participation_state == "holding_place":
            charge.enrollment.participation_state = "removed_for_payment_failure"
            charge.enrollment.ended_at = checked_at
            record_notifications(session, [charge.enrollment.id], "payment_failed", checked_at)
        return additional_id
