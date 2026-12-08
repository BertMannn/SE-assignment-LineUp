from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Row, select
from sqlalchemy.orm import Session, load_only

from .models import Court, User, Venue


def lock_court_for_publication(session: Session, court_id: UUID) -> bool:
    # Serialize publication and court updates while allowing foreign-key key-share locks.
    statement = select(Court.id).where(Court.id == court_id).with_for_update(key_share=True)
    return session.scalar(statement) is not None


def lock_account_authority(session: Session, account_id: UUID) -> bool:
    # FOR SHARE prevents role, assignment and deletion changes through commit.
    statement = select(User.id).where(User.id == account_id).with_for_update(read=True)
    return session.scalar(statement) is not None


def find_account_facilities(
    session: Session, account_id: UUID, *, court_id: UUID | None = None,
) -> Sequence[Row[tuple[str, Venue | None, Court | None]]]:
    court_match = Court.venue_id == Venue.id
    if court_id is not None:
        court_match = court_match & (Court.id == court_id)

    # Keep unmatched rows so the Venue Module can distinguish a missing account,
    # an invalid assignment and an absent or inaccessible court.
    statement = (
        select(User.role, Venue, Court)
        .select_from(User)
        .outerjoin(Venue, (Venue.id == User.authorized_venue_id) & (User.role == "venue_manager"))
        .outerjoin(Court, court_match)
        .where(User.id == account_id)
        .order_by(Court.label, Court.id)
        .options(
            load_only(Venue.id, Venue.name, Venue.location, Venue.supported_sports, raiseload=True),
            load_only(Court.id, Court.venue_id, Court.label, Court.kind, raiseload=True),
        )
        .execution_options(populate_existing=True)
    )
    return session.execute(statement).all()
