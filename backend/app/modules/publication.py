from time import sleep
from uuid import UUID, uuid4

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import (
    ActivityDetails, ActivitySchedule, affected_activities, insert_pending_activity,
    lock_publication_facility, read_activity_availability,
)
from app.data_access.database import DatabaseConnectionError
from app.enrollment.service import expire_unconfirmed_activity


class CourtTimeConflict(Exception):
    """The court slot is already reserved."""


class ActivityPublication:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def publish(self, account_id: UUID, court_id: UUID, schedule: ActivitySchedule) -> ActivityDetails:
        schedule.validate()
        activity_id = uuid4()
        # Retry only failures for which PostgreSQL guarantees transaction abort.
        delays = (0.01, 0.02)
        for attempt in range(len(delays) + 1):
            try:
                with self._sessions.begin() as session:
                    venue, court = lock_publication_facility(session, account_id, court_id)
                    for existing in affected_activities(session, court_id, schedule):
                        expire_unconfirmed_activity(session, existing)
                    session.flush()  # Release expired reservations before inserting the new slot.
                    insert_pending_activity(session, activity_id, court_id, schedule)
                    session.flush()
                    availability = read_activity_availability(session, [activity_id])[activity_id]
                return ActivityDetails(activity_id, venue, court, schedule, "pending", availability)
            except DBAPIError as error:
                state = getattr(error.orig, "sqlstate", None)
                diagnostic = getattr(error.orig, "diag", None)
                if state == "23P01" and getattr(diagnostic, "constraint_name", None) == (
                    "ex_activities_court_schedule"
                ):
                    raise CourtTimeConflict from None
                if error.connection_invalidated:
                    raise DatabaseConnectionError("Publication connection lost") from None
                if state not in {"40001", "40P01"}:
                    raise
                if attempt == len(delays):
                    raise DatabaseConnectionError("Publication transaction could not complete") from None
                sleep(delays[attempt])
        raise AssertionError("Publication attempt loop exhausted")
