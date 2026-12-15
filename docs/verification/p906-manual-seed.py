"""Extend an isolated P8.03 device stack with P9.06 walkthrough fixtures."""

import os
import sys
from datetime import datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text

from app.authentication.passwords import hash_password
from app.config import load_settings
from app.data_access.activities import database_clock
from app.data_access.database import create_database_engine, create_session_factory
from app.data_access.disposable import create_test_engine
from app.data_access.models import Activity, Court, User, Venue
from app.data_access.notifications import read_notifications
from app.enrollment.recovery import EnrollmentRecovery
from app.enrollment.service import EnrollmentAdmission
from app.integrations.payment_provider import SimulatedPaymentProvider
from app.modules.payment import Payment


def prepare(engine, password, *, smoke=False):
    sessions = create_session_factory(engine)
    encoded = hash_password(password)
    zone = ZoneInfo("Europe/Copenhagen")
    with sessions.begin() as session:
        if not smoke and (session.scalar(text("SELECT current_database()")) != "lineup_p803_device" or
                          not session.scalar(select(User.id).where(User.email == "p803-manager@example.test"))):
            raise RuntimeError("Run only in a freshly isolated P8.03 device project")
        if session.scalar(select(User.id).where(User.email == "p906-manager@example.test")):
            raise RuntimeError("P9.06 fixtures already exist. Use a fresh project for a repeat run.")
        now = database_clock(session)
        day = now.astimezone(zone).date() + timedelta(days=2)

        def venue(name, location):
            row = Venue(id=uuid4(), name=name, location=location, supported_sports=["padel", "tennis", "volleyball"])
            session.add(row)
            session.flush()
            return row.id

        def account(name, venue_id=None):
            player_id = uuid4()
            session.add(User(id=player_id, email=f"p906-{name}@example.test", password_hash=encoded,
                             role="venue_manager" if venue_id else "player", authorized_venue_id=venue_id))
            return player_id

        def activity(venue_id, label, sport, minimum, maximum):
            court_id, activity_id = uuid4(), uuid4()
            session.add(Court(id=court_id, venue_id=venue_id, label=label, kind="court", sport_type=sport))
            session.flush()
            start = datetime.combine(day, time(18), zone)
            session.add(Activity(
                id=activity_id, court_id=court_id, sport=sport, minimum_participants=minimum,
                maximum_participants=maximum, price_minor=5250, confirmation_state="pending", starts_at=start,
                ends_at=start + timedelta(hours=1), enrollment_deadline_at=start - timedelta(hours=1),
                cancellation_deadline_at=start - timedelta(hours=1),
            ))
            return activity_id

        primary = venue("P906 Riverside", "Odense")
        secondary = venue("P906 Meadow", "Nyborg")
        account("manager", primary)
        account("other-manager", secondary)
        companion = account("companion")
        activity(primary, "Padel court", "padel", 2, 2)
        activity(secondary, "Padel court", "padel", 2, 4)
        activity(primary, "Publication court", "tennis", 2, 4)
        expired = activity(primary, "Historical volleyball court", "volleyball", 2, 4)
        participants = []
        for label, city in zip("abcde", ["Odense", "Nyborg", "Svendborg", "Assens", "Middelfart"]):
            participants.append(account(f"usability-{label}"))
            activity(venue(f"P906 Session {label.upper()}", city), "Tennis court", "tennis", 1, 4)

    payment = Payment(sessions, SimulatedPaymentProvider(sessions))
    for participant in participants:
        payment.register_method(participant)
    method = payment.register_method(companion)
    EnrollmentAdmission(sessions).join(
        companion, activity_id=expired, enrollment_id=uuid4(), payment_method_id=method.id,
    )
    with sessions.begin() as session:
        session.get_one(Activity, expired).enrollment_deadline_at = database_clock(session)
    EnrollmentRecovery(sessions, payment).run_pass()
    with sessions() as session:
        notice, = read_notifications(session, companion)
        assert notice.type == "activity_cancelled" and notice.activity_id == expired
    print(f"Prepared five usability accounts and P9.06 device fixtures for {day} at 18:00 Copenhagen time.")


def main():
    settings = load_settings()
    smoke = sys.argv[1:] == ["--smoke"]
    if smoke and settings.database_url is not None:
        raise RuntimeError("Smoke mode requires the disposable Compose test database")
    engine = (create_test_engine(settings, os.environ.get("LINEUP_TEST_DB_TOKEN")) if smoke
              else create_database_engine(settings.database_url))
    try:
        if smoke:
            with engine.begin() as connection:
                if inspect(connection).get_table_names():
                    raise RuntimeError("Smoke mode requires a fresh disposable database")
                migration = Config("alembic.ini")
                migration.attributes["connection"] = connection
                command.upgrade(migration, "head")
        prepare(engine, os.environ["LINEUP_P906_PASSWORD"], smoke=smoke)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
