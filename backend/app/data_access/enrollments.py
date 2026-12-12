from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from .models import ConfirmationRun, Enrollment


def find_enrollment(session: Session, enrollment_id: UUID) -> Enrollment | None:
    return session.get(Enrollment, enrollment_id)


def find_owned_enrollment_activity(session: Session, enrollment_id: UUID, player_id: UUID) -> UUID | None:
    return session.scalar(select(Enrollment.activity_id).where(
        Enrollment.id == enrollment_id, Enrollment.player_id == player_id,
    ))


def read_held_places(session: Session, activity_id: UUID, player_id: UUID) -> tuple[int, bool]:
    held = func.count()
    statement = select(held, held.filter(Enrollment.player_id == player_id)).where(
        Enrollment.activity_id == activity_id,
        Enrollment.participation_state == literal_column("'holding_place'"),
    )
    total, owned = session.execute(statement).one()
    return total, owned > 0


def read_held_enrollment_ids(session: Session, activity_id: UUID) -> Sequence[UUID]:
    return session.scalars(
        select(Enrollment.id)
        .where(
            Enrollment.activity_id == activity_id,
            Enrollment.participation_state == literal_column("'holding_place'"),
        )
        .order_by(Enrollment.id)
    ).all()


def read_held_enrollments(session: Session, activity_id: UUID) -> Sequence[Enrollment]:
    return session.scalars(
        select(Enrollment)
        .where(
            Enrollment.activity_id == activity_id,
            Enrollment.participation_state == literal_column("'holding_place'"),
        )
        .order_by(Enrollment.id)
    ).all()


def find_unsettled_run(session: Session, activity_id: UUID) -> ConfirmationRun | None:
    return session.scalars(select(ConfirmationRun).where(
        ConfirmationRun.activity_id == activity_id,
        ConfirmationRun.state.in_(("collecting", "compensating")),
    )).one_or_none()


def count_held_places(session: Session, activity_id: UUID) -> int:
    return session.execute(select(func.count()).select_from(Enrollment).where(
        Enrollment.activity_id == activity_id,
        Enrollment.participation_state == literal_column("'holding_place'"),
    )).scalar_one()


def add_confirmation_run(session: Session, run: ConfirmationRun) -> None:
    session.add(run)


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
