from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.data_access.activities import add_activity, lock_activities, overlap_candidates, read_locked_activity
from app.data_access.models import Activity
from app.data_access.venues import lock_court_for_publication
from app.venue.service import (
    CourtNotFound, CourtSummary, VenueSummary, authorize_publication, resolve_authorized_court,
)

from .schedule import validate_activity_schedule


EnrollmentAvailability = Literal["cancelled", "closed", "payment_processing", "full", "available"]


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


def insert_pending_activity(
    session: Session, activity_id: UUID, court_id: UUID, schedule: ActivitySchedule,
) -> Activity:
    activity = Activity(
        id=activity_id, court_id=court_id, confirmation_state="pending", **asdict(schedule),
    )
    add_activity(session, activity)
    return activity


def enrollment_availability(
    activity: Activity, *, participant_count: int, checked_at: datetime,
) -> EnrollmentAvailability:
    if activity.confirmation_state == "cancelled":
        return "cancelled"
    if activity.enrollment_deadline_at <= checked_at:
        return "closed"
    if activity.confirmation_state == "payment_processing":
        return "payment_processing"
    if participant_count >= activity.maximum_participants:
        return "full"
    return "available"
