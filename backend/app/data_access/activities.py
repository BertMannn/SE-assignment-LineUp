from collections.abc import Sequence
from datetime import UTC, datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import DateTime, and_, func, literal_column, select
from sqlalchemy.orm import Session

from .models import Activity, Enrollment


class ActivityAvailabilityFacts(NamedTuple):
    activity_id: UUID
    confirmation_state: str
    enrollment_deadline_at: datetime
    maximum_participants: int
    participant_count: int
    checked_at: datetime


def read_availability_facts(
    session: Session, activity_ids: Sequence[UUID],
) -> list[ActivityAvailabilityFacts]:
    if not activity_ids:
        return []

    # Keep the fixed predicate visible to PostgreSQL when using a generic plan.
    holding_place = literal_column("'holding_place'")
    statement = (
        select(
            Activity.id, Activity.confirmation_state, Activity.enrollment_deadline_at,
            Activity.maximum_participants, func.count(Enrollment.activity_id),
            func.statement_timestamp(type_=DateTime(timezone=True)),
        )
        .outerjoin(Enrollment, and_(
            Enrollment.activity_id == Activity.id, Enrollment.participation_state == holding_place,
        ))
        .where(Activity.id.in_(activity_ids))
        .group_by(Activity.id)
        .execution_options(autoflush=False)
    )
    return [ActivityAvailabilityFacts(*row) for row in session.execute(statement)]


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
