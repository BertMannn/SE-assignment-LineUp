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


def lock_owned_method(session: Session, player_id: UUID, method_id: UUID) -> bool:
    # FOR KEY SHARE preserves the composite foreign key through commit.
    statement = (
        select(PaymentMethod.id)
        .where(PaymentMethod.id == method_id, PaymentMethod.player_id == player_id)
        .with_for_update(read=True, key_share=True)
    )
    return session.scalar(statement) is not None
