from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import PaymentMethod


def insert_payment_method(
    session: Session, *, method_id: UUID, player_id: UUID, provider_reference: str, registered_at: datetime,
) -> None:
    session.add(PaymentMethod(
        id=method_id, player_id=player_id, provider_reference=provider_reference, registered_at=registered_at,
    ))


def list_payment_methods(session: Session, player_id: UUID) -> Sequence[tuple[UUID, datetime]]:
    statement = (
        select(PaymentMethod.id, PaymentMethod.registered_at)
        .where(PaymentMethod.player_id == player_id)
        .order_by(PaymentMethod.registered_at, PaymentMethod.id)
    )
    return session.execute(statement).tuples().all()
