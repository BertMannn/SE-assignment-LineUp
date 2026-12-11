from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, load_only

from .models import User


def insert_player(
    session: Session, *, account_id: UUID, email: str, password_hash: str
) -> User | None:
    statement = (
        insert(User)
        .values(id=account_id, email=email, password_hash=password_hash,
                role="player", authorized_venue_id=None)
        .on_conflict_do_nothing(constraint="uq_users_email")
        .returning(User)
    )
    return session.scalars(statement).one_or_none()


def find_account_for_login(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == email)).one_or_none()


def find_current_account(session: Session, account_id: UUID, *, lock: bool = False) -> User | None:
    return session.get(
        User, account_id,
        options=[load_only(User.id, User.email, User.role, User.authorized_venue_id, raiseload=True)],
        with_for_update={"read": True} if lock else None,
    )
