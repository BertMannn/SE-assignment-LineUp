from dataclasses import dataclass, field
from datetime import datetime
from time import sleep
from typing import Literal
from uuid import RFC_4122, UUID, uuid4

from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import derive_activity_availability, lock_activity_for_enrollment, start_initial_confirmation
from app.data_access.accounts import find_current_account
from app.data_access.activities import database_clock
from app.data_access.adjustments import read_cancellation_charges
from app.data_access.database import DatabaseConnectionError
from app.data_access.enrollment_status import read_enrollment_statuses
from app.data_access.enrollments import (
    add_confirmation_run, find_enrollment, find_owned_enrollment_activity, find_unsettled_run, insert_held_enrollment,
    read_held_enrollment_ids, read_held_places,
)
from app.data_access.models import Activity, ConfirmationRun, Enrollment
from app.data_access.recovery import request_recovery
from app.modules.payment import (
    authorize_enrollment_method, prepare_enrollment_payments, request_adjustments, stop_collection,
)

from .compensation import advance_compensation, release_expired_places
from .status import EnrollmentDetails, project_enrollment


RejectionCode = Literal[
    "VALIDATION_ERROR", "INVALID_TOKEN", "ROLE_FORBIDDEN", "ACTIVITY_NOT_FOUND", "PAYMENT_METHOD_NOT_FOUND",
    "ENROLLMENT_ID_CONFLICT", "ALREADY_ENROLLED", "ACTIVITY_FULL", "ENROLLMENT_CLOSED",
    "ACTIVITY_PAYMENT_PROCESSING", "ACTIVITY_CANCELLED", "ENROLLMENT_NOT_FOUND",
    "CANCELLATION_DEADLINE_PASSED", "ENROLLMENT_NOT_CANCELLABLE",
]


class EnrollmentRejected(Exception):
    def __init__(self, code: RejectionCode) -> None:
        self.code = code
        super().__init__(code)


def _authorize_player(session: Session, account_id: UUID) -> None:
    account = find_current_account(session, account_id, lock=True)
    if account is None:
        raise EnrollmentRejected("INVALID_TOKEN")
    if account.role != "player":
        raise EnrollmentRejected("ROLE_FORBIDDEN")


@dataclass(frozen=True)
class EnrollmentRecord:
    id: UUID
    activity_id: UUID
    payment_method_id: UUID
    participation_state: str
    accepted_at: datetime
    ended_at: datetime | None

    @classmethod
    def from_enrollment(cls, enrollment: Enrollment) -> "EnrollmentRecord":
        return cls(
            enrollment.id, enrollment.activity_id, enrollment.payment_method_id,
            enrollment.participation_state, enrollment.accepted_at, enrollment.ended_at,
        )


@dataclass(frozen=True)
class JoinResult:
    enrollment: EnrollmentRecord
    created: bool
    details: EnrollmentDetails = field(compare=False)


def _owned_details(session: Session, account_id: UUID, enrollment_id: UUID) -> EnrollmentDetails:
    rows = read_enrollment_statuses(session, account_id, enrollment_id)
    if not rows:
        raise EnrollmentRejected("ENROLLMENT_NOT_FOUND")
    return project_enrollment(rows[0])


class EnrollmentStatus:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def list(self, account_id: UUID) -> list[EnrollmentDetails]:
        with self._sessions() as session:
            _authorize_player(session, account_id)
            return [project_enrollment(facts) for facts in read_enrollment_statuses(session, account_id)]

    def get(self, account_id: UUID, enrollment_id: UUID) -> EnrollmentDetails:
        with self._sessions() as session:
            _authorize_player(session, account_id)
            return _owned_details(session, account_id, enrollment_id)


class EnrollmentCancellation:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def cancel(self, account_id: UUID, enrollment_id: UUID) -> EnrollmentDetails:
        delays = (0.01, 0.02)
        for attempt in range(len(delays) + 1):
            try:
                return self._cancel(account_id, enrollment_id)
            except DBAPIError as error:
                if error.connection_invalidated:
                    # The caller can resolve an uncertain commit by redelivering the same cancellation.
                    raise DatabaseConnectionError("Cancellation connection lost") from None
                if getattr(error.orig, "sqlstate", None) not in {"40001", "40P01"}:
                    raise
                if attempt == len(delays):
                    raise DatabaseConnectionError("Cancellation transaction could not complete") from None
                sleep(delays[attempt])
        raise AssertionError("Cancellation attempt loop exhausted")

    def _cancel(self, account_id: UUID, enrollment_id: UUID) -> EnrollmentDetails:
        with self._sessions.begin() as session:
            # The first read identifies the lock target and does not load an Enrollment into the identity map.
            activity_id = find_owned_enrollment_activity(session, enrollment_id, account_id)
            activity = lock_activity_for_enrollment(session, activity_id) if activity_id is not None else None
            _authorize_player(session, account_id)
            enrollment = find_enrollment(session, enrollment_id) if activity is not None else None
            if activity is None or enrollment is None or (enrollment.player_id, enrollment.activity_id) != (
                account_id, activity.id,
            ):
                raise EnrollmentRejected("ENROLLMENT_NOT_FOUND")
            if enrollment.participation_state == "cancelled_by_player":
                return _owned_details(session, account_id, enrollment_id)
            if enrollment.participation_state != "holding_place" or activity.confirmation_state == "cancelled":
                raise EnrollmentRejected("ENROLLMENT_NOT_CANCELLABLE")
            if activity.confirmation_state == "payment_processing":
                raise EnrollmentRejected("ACTIVITY_PAYMENT_PROCESSING")

            charges = read_cancellation_charges(session, enrollment_id)
            checked_at = database_clock(session)
            if checked_at >= activity.cancellation_deadline_at:
                raise EnrollmentRejected("CANCELLATION_DEADLINE_PASSED")
            if activity.confirmation_state == "pending" and checked_at >= activity.enrollment_deadline_at:
                raise EnrollmentRejected("ENROLLMENT_NOT_CANCELLABLE")

            enrollment.participation_state = "cancelled_by_player"
            enrollment.ended_at = checked_at
            if charges:
                stop_collection(charges, checked_at)
                request_adjustments(session, charges, checked_at, kind="refund")
                request_recovery(session)
            session.flush()
            return _owned_details(session, account_id, enrollment_id)


def _check_admission(
    activity: Activity, *, count: int, already_held: bool, checked_at: datetime,
) -> None:
    availability = derive_activity_availability(
        confirmation_state=activity.confirmation_state, enrollment_deadline_at=activity.enrollment_deadline_at,
        maximum_participants=activity.maximum_participants, participant_count=count, checked_at=checked_at,
    )
    if availability.enrollment_availability == "cancelled":
        raise EnrollmentRejected("ACTIVITY_CANCELLED")
    if availability.enrollment_availability == "closed":
        raise EnrollmentRejected("ENROLLMENT_CLOSED")
    if availability.enrollment_availability == "payment_processing":
        raise EnrollmentRejected("ACTIVITY_PAYMENT_PROCESSING")
    if availability.enrollment_availability == "full":
        raise EnrollmentRejected("ACTIVITY_FULL")
    if already_held:
        raise EnrollmentRejected("ALREADY_ENROLLED")


def _prepare_initial_confirmation(session: Session, activity: Activity, checked_at: datetime) -> None:
    # Resolve any enrollment UUID collision before writing the cohort's dependent records.
    session.flush()
    cohort_ids = read_held_enrollment_ids(session, activity.id)
    if len(cohort_ids) != activity.minimum_participants:
        raise RuntimeError("Initial confirmation requires exactly the minimum held places")

    start_initial_confirmation(activity)
    run = ConfirmationRun(id=uuid4(), activity_id=activity.id, state="collecting", started_at=checked_at)
    add_confirmation_run(session, run)
    session.flush()
    prepare_enrollment_payments(
        session, run_id=run.id, enrollment_ids=cohort_ids, amount_minor=activity.price_minor, created_at=checked_at,
    )
    request_recovery(session)


class EnrollmentAdmission:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def join(
        self, account_id: UUID, *, activity_id: UUID, enrollment_id: UUID, payment_method_id: UUID,
    ) -> JoinResult:
        """Join on behalf of an authenticated token subject supplied by the caller."""
        if enrollment_id.variant != RFC_4122 or enrollment_id.version != 4:
            raise EnrollmentRejected("VALIDATION_ERROR")

        # Match publication's bounded retry policy for errors that guarantee an abort.
        delays = (0.01, 0.02)
        resolve_only = False
        for attempt in range(len(delays) + 1):
            try:
                try:
                    return self._join(account_id, activity_id, enrollment_id, payment_method_id, resolve_only=resolve_only)
                except IntegrityError as error:
                    state = getattr(error.orig, "sqlstate", None)
                    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
                    if state == "23505" and constraint == "uq_enrollments_held_activity_player":
                        raise EnrollmentRejected("ALREADY_ENROLLED") from None
                    if state != "23505" or constraint != "enrollments_pkey":
                        raise
                    # The failed transaction is closed. Resolve the committed UUID in a fresh one.
                    resolve_only = True
                    return self._join(account_id, activity_id, enrollment_id, payment_method_id, resolve_only=True)
            except DBAPIError as error:
                if error.connection_invalidated:
                    raise DatabaseConnectionError("Enrollment connection lost") from None
                if getattr(error.orig, "sqlstate", None) not in {"40001", "40P01"}:
                    raise
                if attempt == len(delays):
                    raise DatabaseConnectionError("Enrollment transaction could not complete") from None
                sleep(delays[attempt])
        raise AssertionError("Enrollment attempt loop exhausted")

    def _join(
        self, account_id: UUID, activity_id: UUID, enrollment_id: UUID, payment_method_id: UUID,
        *, resolve_only: bool,
    ) -> JoinResult:
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            _authorize_player(session, account_id)

            existing = find_enrollment(session, enrollment_id)
            if existing is not None and (existing.player_id, existing.activity_id, existing.payment_method_id) != (
                account_id, activity_id, payment_method_id,
            ):
                raise EnrollmentRejected("ENROLLMENT_ID_CONFLICT")
            if activity is None:
                raise EnrollmentRejected("ACTIVITY_NOT_FOUND")
            if existing is not None:
                return JoinResult(
                    EnrollmentRecord.from_enrollment(existing), created=False,
                    details=_owned_details(session, account_id, enrollment_id),
                )
            if resolve_only:
                raise EnrollmentRejected("ENROLLMENT_ID_CONFLICT")

            if not authorize_enrollment_method(session, account_id, payment_method_id):
                raise EnrollmentRejected("PAYMENT_METHOD_NOT_FOUND")
            count, already_held = read_held_places(session, activity_id, account_id)
            checked_at = database_clock(session)
            _check_admission(activity, count=count, already_held=already_held, checked_at=checked_at)
            enrollment = insert_held_enrollment(
                session, enrollment_id=enrollment_id, activity_id=activity_id, player_id=account_id,
                payment_method_id=payment_method_id, accepted_at=checked_at,
            )
            if activity.confirmation_state == "confirmed":
                # The enrollment holds the selected method and the Payment snapshots the price.
                session.flush()
                prepare_enrollment_payments(
                    session, run_id=None, enrollment_ids=[enrollment.id],
                    amount_minor=activity.price_minor, created_at=checked_at,
                )
                request_recovery(session)
            elif count + 1 >= activity.minimum_participants:
                _prepare_initial_confirmation(session, activity, checked_at)
            # Build the response while the admission authorization and all writes share this transaction.
            session.flush()
            return JoinResult(
                EnrollmentRecord.from_enrollment(enrollment), created=True,
                details=_owned_details(session, account_id, enrollment_id),
            )


def expire_unconfirmed_activity(session: Session, activity: Activity) -> None:
    """Apply the expiry transition to a freshly read, locked activity."""
    if activity.confirmation_state == "confirmed":
        return
    checked_at = database_clock(session)
    if checked_at < activity.enrollment_deadline_at:
        return
    if activity.confirmation_state in {"payment_processing", "cancelled"}:
        run = find_unsettled_run(session, activity.id)
        if run is not None:
            advance_compensation(session, activity, run, expiry_checked_at=checked_at)
            request_recovery(session)
            return
    release_expired_places(session, activity, checked_at)
