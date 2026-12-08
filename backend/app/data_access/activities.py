from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Activity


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
