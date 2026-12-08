from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Court, User, Venue, normalize_email


class ProvisioningConflict(RuntimeError):
    """An existing record conflicts with a reserved demonstration identity."""


@dataclass(frozen=True)
class DemoFacility:
    slug: str
    venue_name: str
    location: str
    court_label: str
    court_kind: str
    sport: str
    capacity: int | None

    @property
    def manager_email(self) -> str:
        return f"manager.{self.slug}@example.test"

    def identity(self, entity: str) -> UUID:
        return uuid5(_DEMO_NAMESPACE, f"{self.slug}/{entity}")


_DEMO_NAMESPACE = UUID("a37c5a5b-f085-4ea2-b5bf-af020ac1a3ee")
DEMO_FACILITIES = (
    DemoFacility(
        "harbor", "Harbor Sports Hall", "Odense, Harbor District", "Hall A", "court", "badminton", 4
    ),
    DemoFacility(
        "meadow", "Meadow Sports Ground", "Odense, Meadow District", "Pitch 1", "field",
        "football", None,
    ),
)


def ensure_demo_facility(session: Session, facility: DemoFacility) -> UUID:
    venue_id = facility.identity("venue")
    court_id = facility.identity("court")
    venue = session.get(Venue, venue_id, with_for_update=True)
    if venue is None:
        session.add(
            Venue(
                id=venue_id,
                name=facility.venue_name,
                location=facility.location,
                contact_information=f"contact.{facility.slug}@example.test",
                supported_sports=[facility.sport],
            )
        )
        session.flush()
    elif (venue.name, venue.location) != (facility.venue_name, facility.location):
        raise ProvisioningConflict("A demonstration venue identity conflicts with an existing venue")

    court = session.get(Court, court_id, with_for_update=True)
    if court is None:
        session.add(
            Court(
                id=court_id,
                venue_id=venue_id,
                label=facility.court_label,
                kind=facility.court_kind,
                sport_type=facility.sport,
                participant_capacity=facility.capacity,
            )
        )
    elif (court.venue_id, court.label, court.kind) != (
        venue_id, facility.court_label, facility.court_kind
    ):
        raise ProvisioningConflict("A demonstration court identity conflicts with an existing court")
    return venue_id


def ensure_demo_manager(
    session: Session, facility: DemoFacility, venue_id: UUID, make_password_hash: Callable[[], str]
) -> bool:
    manager_id = facility.identity("manager")
    email = normalize_email(session, facility.manager_email)
    existing = session.execute(
        select(User.id, User.email, User.role, User.authorized_venue_id)
        .where((User.id == manager_id) | (User.email == email))
        .with_for_update()
    ).all()
    if existing:
        if existing != [(manager_id, email, "venue_manager", venue_id)]:
            raise ProvisioningConflict("A demonstration manager identity conflicts with an existing account")
        return False

    session.add(
        User(
            id=manager_id,
            email=email,
            password_hash=make_password_hash(),
            role="venue_manager",
            authorized_venue_id=venue_id,
        )
    )
    return True


def lock_demo_provisioning(session: Session) -> None:
    # Serialize provisioning runs in this database until commit or rollback.
    session.execute(select(func.pg_advisory_xact_lock(319_301)))
