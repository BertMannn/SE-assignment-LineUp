from collections.abc import Iterable
from datetime import datetime
from typing import Literal, NamedTuple
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import Enrollment, Notification


NotificationType = Literal["activity_confirmed", "activity_cancelled", "payment_failed"]


class NotificationRecord(NamedTuple):
    id: UUID
    type: NotificationType
    activity_id: UUID
    created_at: datetime


def record_notifications(
    session: Session, enrollment_ids: Iterable[UUID], event: NotificationType, created_at: datetime,
) -> None:
    rows = [
        {"id": uuid4(), "enrollment_id": enrollment_id, "type": event, "created_at": created_at}
        for enrollment_id in enrollment_ids
    ]
    if rows:
        session.execute(insert(Notification).execution_options(autoflush=False).on_conflict_do_nothing(
            constraint="uq_notifications_enrollment_type",
        ), rows)


def read_notifications(session: Session, player_id: UUID) -> list[NotificationRecord]:
    statement = (
        select(Notification.id, Notification.type, Enrollment.activity_id, Notification.created_at)
        .join(Enrollment, Enrollment.id == Notification.enrollment_id)
        .where(Enrollment.player_id == player_id)
        .order_by(Notification.created_at.desc(), Notification.id)
    )
    return [NotificationRecord(*row) for row in session.execute(statement)]
