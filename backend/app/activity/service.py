from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from typing import Literal, cast
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.data_access.activities import (
    DiscoveryFacts, add_activity, lock_activities, overlap_candidates, read_availability_facts,
    read_discovery_facts, read_locked_activity, read_manager_activity_facts,
)
from app.data_access.models import Activity
from app.data_access.venues import lock_court_for_publication
from app.venue.service import (
    CourtNotFound, CourtSummary, VenueAccessDenied, VenueAccountNotFound, VenueRoleForbidden, VenueSummary,
    authorize_publication, resolve_authorized_court,
)

from .schedule import validate_activity_schedule


EnrollmentAvailability = Literal["cancelled", "closed", "payment_processing", "full", "available"]
ConfirmationStatus = Literal["pending", "payment_processing", "confirmed", "cancelled"]


class ActivityNotFound(LookupError):
    """The UUID does not identify a published activity."""


@dataclass(frozen=True)
class ActivityAvailability:
    participant_count: int
    remaining_capacity: int
    enrollment_availability: EnrollmentAvailability


@dataclass(frozen=True)
class ActivitySchedule:
    sport: str
    starts_at: datetime
    ends_at: datetime
    enrollment_deadline_at: datetime
    cancellation_deadline_at: datetime
    minimum_participants: int
    maximum_participants: int
    price_minor: int

    def validate(self) -> None:
        validate_activity_schedule(**asdict(self))


@dataclass(frozen=True)
class ActivityDetails:
    id: UUID
    venue: VenueSummary
    court: CourtSummary
    schedule: ActivitySchedule
    confirmation_status: ConfirmationStatus
    availability: ActivityAvailability


class ActivityDiscovery:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def list_available(
        self, sport: str | None, *, location: str | None = None, start_date: date | None = None,
    ) -> list[ActivityDetails]:
        with self._sessions() as session:
            available = []
            for facts in read_discovery_facts(session, sport=sport, location=location, start_date=start_date):
                details = project_activity(facts)
                if details.availability.enrollment_availability == "available":
                    available.append(details)
            return available

    def get(self, activity_id: UUID) -> ActivityDetails:
        with self._sessions() as session:
            facts = read_discovery_facts(session, activity_id=activity_id)
            if not facts:
                raise ActivityNotFound
            row, = facts
            return project_activity(row)


class ActivityMonitoring:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def list(self, account_id: UUID) -> list[ActivityDetails]:
        with self._sessions() as session:
            scope = read_manager_activity_facts(session, account_id)
            if scope is None:
                raise VenueAccountNotFound
            role, venue_id, activities = scope
            if role != "venue_manager":
                raise VenueRoleForbidden
            if venue_id is None:
                raise VenueAccessDenied
            return [project_activity(facts) for facts in activities]


def project_activity(facts: DiscoveryFacts) -> ActivityDetails:
    activity = facts.activity
    return ActivityDetails(
        id=activity.id,
        venue=VenueSummary(facts.venue_id, facts.venue_name, facts.venue_location),
        court=CourtSummary(facts.court_id, facts.court_label, cast(Literal["court", "field"], facts.court_kind)),
        schedule=ActivitySchedule(
            sport=activity.sport, starts_at=activity.starts_at, ends_at=activity.ends_at,
            enrollment_deadline_at=activity.enrollment_deadline_at,
            cancellation_deadline_at=activity.cancellation_deadline_at,
            minimum_participants=activity.minimum_participants, maximum_participants=activity.maximum_participants,
            price_minor=activity.price_minor,
        ),
        confirmation_status=cast(ConfirmationStatus, activity.confirmation_state),
        availability=derive_activity_availability(
            confirmation_state=activity.confirmation_state, enrollment_deadline_at=activity.enrollment_deadline_at,
            maximum_participants=activity.maximum_participants, participant_count=facts.participant_count,
            checked_at=facts.checked_at,
        ),
    )


def lock_publication_facility(
    session: Session, account_id: UUID, court_id: UUID,
) -> tuple[VenueSummary, CourtSummary]:
    # Reject requests that already lack venue authority before acquiring row locks.
    resolve_authorized_court(session, account_id, court_id)
    court_locked = lock_court_for_publication(session, court_id)
    venue, court = authorize_publication(session, account_id, court_id)
    if not court_locked:
        # A concurrent insert can appear in the authority query's newer snapshot.
        raise CourtNotFound
    return venue, court


def affected_activities(
    session: Session, court_id: UUID, schedule: ActivitySchedule,
) -> Iterator[Activity]:
    candidates = overlap_candidates(session, court_id, schedule.starts_at, schedule.ends_at)
    if candidates:
        locked = lock_activities(session, candidates)
        for activity_id in locked:
            activity = read_locked_activity(session, activity_id)
            if (activity.court_id == court_id and activity.starts_at < schedule.ends_at
                    and activity.ends_at > schedule.starts_at):
                yield activity


def lock_activity_for_enrollment(session: Session, activity_id: UUID) -> Activity | None:
    if not lock_activities(session, [activity_id]):
        return None
    return read_locked_activity(session, activity_id)


def start_initial_confirmation(activity: Activity) -> None:
    """Transition the locked activity within Enrollment's threshold transaction."""
    if activity.confirmation_state != "pending":
        raise ValueError("Initial confirmation requires a pending activity")
    activity.confirmation_state = "payment_processing"


def confirm_activity(activity: Activity) -> None:
    """Confirm the locked activity after Enrollment verifies the complete cohort."""
    if activity.confirmation_state != "payment_processing":
        raise ValueError("Activity confirmation requires payment processing")
    activity.confirmation_state = "confirmed"


def close_expired_activity(activity: Activity) -> None:
    """Release the court for an expired unconfirmed activity under the Activity lock."""
    if activity.confirmation_state in {"pending", "payment_processing"}:
        activity.confirmation_state = "cancelled"


def reopen_after_compensation(activity: Activity) -> None:
    """Reopen the locked activity after Enrollment settles the failed run."""
    if activity.confirmation_state != "payment_processing":
        raise ValueError("Reopening requires payment processing")
    activity.confirmation_state = "pending"


def insert_pending_activity(
    session: Session, activity_id: UUID, court_id: UUID, schedule: ActivitySchedule,
) -> Activity:
    activity = Activity(
        id=activity_id, court_id=court_id, confirmation_state="pending", **asdict(schedule),
    )
    add_activity(session, activity)
    return activity


def derive_activity_availability(
    *, confirmation_state: str, enrollment_deadline_at: datetime, maximum_participants: int,
    participant_count: int, checked_at: datetime,
) -> ActivityAvailability:
    if enrollment_deadline_at.utcoffset() is None or checked_at.utcoffset() is None:
        raise ValueError("Availability requires timezone-aware timestamps.")

    # Preserve a negative remainder if persisted data exceeds the activity limit.
    remaining_capacity = maximum_participants - participant_count
    availability: EnrollmentAvailability
    if confirmation_state == "cancelled":
        availability = "cancelled"
    elif checked_at.astimezone(UTC) >= enrollment_deadline_at.astimezone(UTC):
        availability = "closed"
    elif confirmation_state == "payment_processing":
        availability = "payment_processing"
    elif remaining_capacity <= 0:
        availability = "full"
    else:
        availability = "available"
    return ActivityAvailability(participant_count, remaining_capacity, availability)


def read_activity_availability(
    session: Session, activity_ids: Sequence[UUID], *, checked_at: datetime | None = None,
) -> dict[UUID, ActivityAvailability]:
    """Project stored activities from one snapshot without flushing caller changes."""
    if checked_at is not None and checked_at.utcoffset() is None:
        raise ValueError("Availability requires a timezone-aware reference time.")

    return {
        facts.activity_id: derive_activity_availability(
            confirmation_state=facts.confirmation_state,
            enrollment_deadline_at=facts.enrollment_deadline_at,
            maximum_participants=facts.maximum_participants,
            participant_count=facts.participant_count,
            checked_at=facts.checked_at if checked_at is None else checked_at,
        )
        for facts in read_availability_facts(session, activity_ids)
    }
