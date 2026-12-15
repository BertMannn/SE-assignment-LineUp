from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Date, DateTime, Select, and_, cast, func, literal, literal_column, select
from sqlalchemy.orm import Session

from .models import Activity, Court, Enrollment, User, Venue


class ActivityAvailabilityFacts(NamedTuple):
    activity_id: UUID
    confirmation_state: str
    enrollment_deadline_at: datetime
    maximum_participants: int
    participant_count: int
    checked_at: datetime


class DiscoveryFacts(NamedTuple):
    activity: Activity
    venue_id: UUID
    venue_name: str
    venue_location: str
    court_id: UUID
    court_label: str
    court_kind: str
    participant_count: int
    checked_at: datetime


def _with_availability(statement: Select) -> Select:
    # Keep the fixed predicate visible to PostgreSQL when using a generic plan.
    holding_place = literal_column("'holding_place'")
    return (
        statement.add_columns(
            func.count(Enrollment.activity_id).label("participant_count"),
            func.statement_timestamp(type_=DateTime(timezone=True)).label("checked_at"),
        )
        .outerjoin_from(Activity, Enrollment, and_(
            Enrollment.activity_id == Activity.id, Enrollment.participation_state == holding_place,
        ))
        .group_by(Activity.id)
        .execution_options(autoflush=False)
    )


def read_availability_facts(
    session: Session, activity_ids: Sequence[UUID],
) -> list[ActivityAvailabilityFacts]:
    if not activity_ids:
        return []

    statement = _with_availability(select(
        Activity.id, Activity.confirmation_state, Activity.enrollment_deadline_at,
        Activity.maximum_participants,
    )).where(Activity.id.in_(activity_ids))
    return [ActivityAvailabilityFacts(*row) for row in session.execute(statement)]


def _activity_projection() -> Select:
    return select(
        Activity, Venue.id.label("venue_id"), Venue.name.label("venue_name"), Venue.location.label("venue_location"),
        Court.id.label("facility_court_id"), Court.label.label("court_label"), Court.kind.label("court_kind"),
    )


def select_discovery_facts() -> Select:
    # Join the public facility fields into the same snapshot as the schedule and held count.
    return (
        _with_availability(_activity_projection()).join_from(Activity, Court, Activity.court_id == Court.id)
        .join_from(Court, Venue, Court.venue_id == Venue.id)
        .group_by(Court.id, Venue.id)
    )


def read_discovery_facts(
    session: Session, *, sport: str | None = None, activity_id: UUID | None = None,
    location: str | None = None, start_date: date | None = None,
) -> list[DiscoveryFacts]:
    statement = select_discovery_facts().order_by(Activity.starts_at, Activity.id)
    if sport is not None:
        statement = statement.where(Activity.sport == sport)
    if activity_id is not None:
        statement = statement.where(Activity.id == activity_id)
    if location is not None:
        statement = statement.where(Venue.location.icontains(location, autoescape=True))
    if start_date is not None:
        day = literal(start_date, type_=Date)
        # Convert each local midnight independently to cover 23- and 25-hour days.
        start = func.timezone("Europe/Copenhagen", cast(day, DateTime()))
        end = func.timezone("Europe/Copenhagen", cast(day + 1, DateTime()))
        statement = statement.where(Activity.starts_at >= start, Activity.starts_at < end)
    return [DiscoveryFacts(*row) for row in session.execute(statement)]


def read_manager_activity_facts(
    session: Session, account_id: UUID,
) -> tuple[str, UUID | None, list[DiscoveryFacts]] | None:
    # The outer joins preserve the authority row even when there are no activities.
    statement = (
        _activity_projection()
        .select_from(User)
        .outerjoin(Venue, (Venue.id == User.authorized_venue_id) & (User.role == "venue_manager"))
        .outerjoin(Court, Court.venue_id == Venue.id)
        .outerjoin(Activity, Activity.court_id == Court.id)
        .where(User.id == account_id)
        .group_by(User.id, Venue.id, Court.id)
        .order_by(Activity.starts_at, Activity.id)
    )
    rows = session.execute(_with_availability(statement).add_columns(User.role)).all()
    if not rows:
        return None
    return rows[0].role, rows[0].venue_id, [
        DiscoveryFacts(*row[:-1]) for row in rows if row[0] is not None
    ]


def overlap_candidates(
    session: Session, court_id: UUID, starts_at: datetime, ends_at: datetime,
) -> Sequence[UUID]:
    return session.scalars(select(Activity.id).where(
        Activity.court_id == court_id,
        Activity.confirmation_state != "cancelled",
        Activity.starts_at < ends_at,
        Activity.ends_at > starts_at,
    )).all()


def lock_activities(session: Session, ids: Sequence[UUID]) -> Sequence[UUID]:
    return session.scalars(
        select(Activity.id).where(Activity.id.in_(ids)).order_by(Activity.id)
        .with_for_update(key_share=True)
    ).all()


def read_locked_activity(session: Session, activity_id: UUID) -> Activity:
    return session.get_one(Activity, activity_id, populate_existing=True)


def database_clock(session: Session) -> datetime:
    return session.execute(select(func.clock_timestamp())).scalar_one().astimezone(UTC)


def add_activity(session: Session, activity: Activity) -> None:
    session.add(activity)
