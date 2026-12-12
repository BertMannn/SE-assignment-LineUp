"""Seed the dedicated P7.06 device database from the running API image."""

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, text

from app.authentication.passwords import hash_password
from app.config import load_settings
from app.data_access.database import create_database_engine, create_session_factory
from app.data_access.models import Activity, Court, User, Venue
from app.enrollment.recovery import EnrollmentRecovery
from app.enrollment.service import EnrollmentAdmission
from app.integrations.payment_provider import SimulatedPaymentProvider
from app.modules.payment import Payment


DATABASE = "lineup_p706_device"
RECOVERY_ACTIVITY = UUID("76b6ab7b-ae7e-41c5-91ae-87cde0a7d606")


def main() -> None:
    engine = create_database_engine(load_settings().database_url)
    sessions = create_session_factory(engine)
    try:
        with sessions.begin() as session:
            if session.scalar(text("SELECT current_database()")) != DATABASE:
                raise RuntimeError("The P7.06 device fixture requires its own database")
            if session.scalar(select(User.id).limit(1)) is not None:
                raise RuntimeError("The P7.06 device database is already populated")
            now = datetime.now(UTC)
            venue = Venue(id=uuid4(), name="P7.06 device venue", location="Odense")
            participant_a, participant_b = uuid4(), uuid4()
            session.add(venue)
            session.flush()
            session.add_all(User(id=identity, email=email, role="player", password_hash=hash_password(
                os.environ["LINEUP_P706_PASSWORD"],
            )) for identity, email in (
                (participant_a, "p706-a@example.test"), (participant_b, "p706-b@example.test"),
            ))
            cases = [
                ("badminton", "Below minimum", 2, uuid4()),
                ("basketball", "Threshold", 1, uuid4()),
                ("tennis", "Already confirmed", 1, uuid4()),
                ("table-tennis", "Interrupted response", 1, RECOVERY_ACTIVITY),
            ]
            for sport, label, _, _ in cases:
                session.add(Court(id=uuid4(), venue_id=venue.id, label=label, kind="court", sport_type=sport))
            session.flush()
            courts = dict(session.execute(select(Court.label, Court.id)).all())
            for sport, label, minimum, identity in cases:
                session.add(Activity(
                    id=identity, court_id=courts[label], sport=sport, minimum_participants=minimum,
                    maximum_participants=4, price_minor=5250, confirmation_state="pending",
                    enrollment_deadline_at=now + timedelta(days=1), cancellation_deadline_at=now + timedelta(days=1),
                    starts_at=now + timedelta(days=2), ends_at=now + timedelta(days=2, hours=1),
                ))
        payment = Payment(sessions, SimulatedPaymentProvider(sessions))
        registered = payment.register_method(participant_b)
        tennis = cases[2][3]
        EnrollmentAdmission(sessions).join(
            participant_b, activity_id=tennis, enrollment_id=uuid4(), payment_method_id=registered.id,
        )
        EnrollmentRecovery(sessions, payment).run_pass()
        with sessions() as session:
            if session.get_one(Activity, tennis).confirmation_state != "confirmed":
                raise RuntimeError("The initial tennis fixture charge did not settle")
        print("Prepared four P7.06 activities and two Players")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
