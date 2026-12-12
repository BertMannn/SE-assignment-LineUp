from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import lock_activity_for_enrollment
from app.data_access.activities import database_clock
from app.data_access.payments import read_charge
from app.modules.payment import ChargeDispatchRejected, ChargeRequest, ChargeResult, Payment

from .compensation import advance_compensation


class EnrollmentChargeDispatch:
    def __init__(self, sessions: sessionmaker[Session], payment: Payment) -> None:
        self._sessions = sessions
        self._payment = payment

    def dispatch(self, activity_id: UUID, attempt_id: UUID) -> ChargeResult:
        request = self._prepare(activity_id, attempt_id, stopped=False)
        return self._payment.submit_charge(request)

    def resolve_stopped(self, activity_id: UUID, attempt_id: UUID) -> ChargeResult:
        request = self._prepare(activity_id, attempt_id, stopped=True)
        return self._payment.resolve_or_suppress_charge(request)

    def _prepare(self, activity_id: UUID, attempt_id: UUID, *, stopped: bool) -> ChargeRequest:
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            if activity is None:
                raise ChargeDispatchRejected("Activity is unavailable for collection")
            charge = read_charge(session, activity_id, attempt_id)
            if charge is None:
                raise ChargeDispatchRejected("Charge is unavailable for collection")
            checked_at = database_clock(session)
            held = charge.enrollment.participation_state == "holding_place"
            if charge.run is None:
                # An accepted late join can collect after the enrollment window closes.
                if activity.confirmation_state == "confirmed" and stopped and (
                    charge.enrollment.participation_state == "cancelled_by_player" and charge.payment.state == "stopping"
                ):
                    return self._payment.prepare_stopped_charge_resolution(charge)
                if stopped or activity.confirmation_state != "confirmed" or not held:
                    raise ChargeDispatchRejected("Late-join collection is no longer authorized")
                return self._payment.prepare_charge(charge, checked_at)
            closed = checked_at >= activity.enrollment_deadline_at
            if stopped:
                if not (
                    closed or activity.confirmation_state == "cancelled" or charge.run.state == "compensating"
                    or charge.payment.state == "stopping" or not held
                ):
                    raise ChargeDispatchRejected("Initial collection has no stop decision")
                request = self._payment.prepare_stopped_charge_resolution(charge)
                if closed or activity.confirmation_state == "cancelled":
                    advance_compensation(session, activity, charge.run, expiry_checked_at=checked_at)
                return request
            if (
                closed or activity.confirmation_state != "payment_processing" or charge.run.state != "collecting"
                or not held
            ):
                raise ChargeDispatchRejected("Initial collection is no longer authorized")
            return self._payment.prepare_charge(charge, checked_at)
