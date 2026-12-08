from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .database import metadata


# Unicode White_Space, fixed explicitly so trimming does not depend on the database locale.
_EMAIL_WHITESPACE = (
    r"U&'\0009\000A\000B\000C\000D\0020\0085\00A0\1680\2000\2001\2002"
    r"\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'"
)


def _normalized_email_sql(expression: str) -> str:
    return (
        f"pg_catalog.lower(pg_catalog.btrim({expression}, {_EMAIL_WHITESPACE}) "
        'COLLATE pg_catalog.pg_unicode_fast) COLLATE pg_catalog."C"'
    )


_NORMALIZE_EMAIL = text(f"SELECT {_normalized_email_sql(':email')}")


def normalize_email(session: Session, email: str) -> str:
    return session.execute(_NORMALIZE_EMAIL, {"email": email}).scalar_one()


class Base(DeclarativeBase):
    metadata = metadata


class Venue(Base):
    __tablename__ = "venues"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text)
    contact_information: Mapped[str | None] = mapped_column(Text)
    supported_sports: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint(
            f"email = {_normalized_email_sql('email')}", name="ck_users_email_normalized"
        ),
        CheckConstraint(
            "(role = 'player' AND authorized_venue_id IS NULL) OR "
            "(role = 'venue_manager' AND authorized_venue_id IS NOT NULL)",
            name="ck_users_role_venue",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text(collation="C"))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    authorized_venue_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("venues.id", name="fk_users_authorized_venue", ondelete="RESTRICT")
    )


class Court(Base):
    __tablename__ = "courts"
    __table_args__ = (
        CheckConstraint("kind IN ('court', 'field')", name="ck_courts_kind"),
        CheckConstraint("participant_capacity > 0", name="ck_courts_positive_capacity"),
        Index("ix_courts_venue_id", "venue_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    venue_id: Mapped[UUID] = mapped_column(
        ForeignKey("venues.id", name="fk_courts_venue", ondelete="RESTRICT")
    )
    label: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    sport_type: Mapped[str | None] = mapped_column(Text)
    participant_capacity: Mapped[int | None] = mapped_column(Integer)
