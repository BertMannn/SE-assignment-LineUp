from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.data_access.models import Court, Venue
from app.data_access.venues import find_account_facilities, lock_account_authority


class VenueAccountNotFound(LookupError):
    """The token subject no longer identifies an account."""


class VenueRoleForbidden(PermissionError):
    """The current account role cannot manage venues."""


class VenueAccessDenied(PermissionError):
    """The manager has no valid current venue assignment."""


class CourtNotFound(LookupError):
    """The requested court is absent from the authorized venue."""


@dataclass(frozen=True)
class VenueSummary:
    id: UUID
    name: str
    location: str


@dataclass(frozen=True)
class CourtSummary:
    id: UUID
    label: str
    kind: Literal["court", "field"]


@dataclass(frozen=True)
class VenueSelection:
    venue: VenueSummary
    supported_sports: list[str]
    courts: list[CourtSummary]


def _authorized_facilities(
    session: Session, account_id: UUID, *, court_id: UUID | None = None,
) -> tuple[Venue, list[Court]]:
    rows = find_account_facilities(session, account_id, court_id=court_id)
    if not rows:
        raise VenueAccountNotFound
    role, venue, _ = rows[0]
    if role != "venue_manager":
        raise VenueRoleForbidden
    if venue is None:
        raise VenueAccessDenied
    return venue, [court for _, _, court in rows if court is not None]


def resolve_authorized_court(session: Session, account_id: UUID, court_id: UUID) -> Court:
    """Check current authority inside the caller's transaction without taking locks."""
    _, court = _authorized_facility(session, account_id, court_id)
    return court


def _authorized_facility(session: Session, account_id: UUID, court_id: UUID) -> tuple[Venue, Court]:
    venue, courts = _authorized_facilities(session, account_id, court_id=court_id)
    if not courts:
        raise CourtNotFound("Court not found")
    return venue, courts[0]


def authorize_publication(
    session: Session, account_id: UUID, court_id: UUID,
) -> tuple[VenueSummary, CourtSummary]:
    """Check current authority after the caller has attempted to lock the court."""
    if not lock_account_authority(session, account_id):
        raise VenueAccountNotFound
    venue, court = _authorized_facility(session, account_id, court_id)
    return (
        VenueSummary(venue.id, venue.name, venue.location),
        CourtSummary(court.id, court.label, cast(Literal["court", "field"], court.kind)),
    )


class VenueAccess:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def select_venue(self, account_id: UUID) -> VenueSelection:
        with self._sessions() as session:
            venue, courts = _authorized_facilities(session, account_id)
            return VenueSelection(
                venue=VenueSummary(venue.id, venue.name, venue.location),
                supported_sports=list(venue.supported_sports),
                courts=[
                    CourtSummary(court.id, court.label, cast(Literal["court", "field"], court.kind))
                    for court in courts
                ],
            )
