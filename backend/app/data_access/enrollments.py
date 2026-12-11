from datetime import datetime
from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from .models import Enrollment


def find_enrollment(session: Session, enrollment_id: UUID) -> Enrollment | None:
    return session.get(Enrollment, enrollment_id)


def read_held_places(session: Session, activity_id: UUID, player_id: UUID) -> tuple[int, bool]:
    held = func.count()
    statement = select(held, held.filter(Enrollment.player_id == player_id)).where(
        Enrollment.activity_id == activity_id,
        Enrollment.participation_state == literal_column("'holding_place'"),
    )
    total, owned = session.execute(statement).one()
    return total, owned > 0


def insert_held_enrollment(
    session: Session, *, enrollment_id: UUID, activity_id: UUID, player_id: UUID,
    payment_method_id: UUID, accepted_at: datetime,
) -> Enrollment:
    enrollment = Enrollment(
        id=enrollment_id, activity_id=activity_id, player_id=player_id,
        payment_method_id=payment_method_id, accepted_at=accepted_at,
        participation_state="holding_place", ended_at=None,
    )
    session.add(enrollment)
    return enrollment
