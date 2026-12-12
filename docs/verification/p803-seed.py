"""Prepare deterministic smoke fixtures before the isolated API worker starts."""

import os
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, text

from app.authentication.passwords import hash_password
from app.config import load_settings
from app.data_access.activities import database_clock
from app.data_access.database import create_database_engine, create_session_factory
from app.data_access.models import Activity, Court, Enrollment, PaymentAttempt, User, Venue
from app.enrollment.confirmation import EnrollmentConfirmation
from app.enrollment.recovery import EnrollmentRecovery
from app.enrollment.service import EnrollmentAdmission
from app.integrations.payment_provider import SimulatedPaymentProvider
from app.modules.payment import Payment


DEVICE_LOSS = UUID("76b6ab7b-ae7e-41c5-91ae-87cde0a7d603")
HOST_LOSS = UUID("76b6ab7b-ae7e-41c5-91ae-87cde0a7d604")


def main():
    engine = create_database_engine(load_settings().database_url)
    sessions = create_session_factory(engine)
    try:
        with sessions.begin() as session:
            if session.scalar(text("SELECT current_database()")) != "lineup_p803_device" or session.scalar(select(User.id).limit(1)):
                raise RuntimeError("The smoke fixture requires an empty P8.03 device database")
            now = database_clock(session)
            a, b, manager, venue = (uuid4() for _ in range(4))
            password = hash_password(os.environ["LINEUP_P803_PASSWORD"])
            session.add(Venue(id=venue, name="P8.03 device venue", location="Odense",
                              supported_sports=["basketball", "badminton", "tennis", "volleyball", "table-tennis", "squash", "padel"]))
            session.flush()
            session.add_all([
                User(id=a, email="p803-a@example.test", password_hash=password, role="player"),
                User(id=b, email="p803-b@example.test", password_hash=password, role="player"),
                User(id=manager, email="p803-manager@example.test", password_hash=password,
                     role="venue_manager", authorized_venue_id=venue),
            ])
            cases = [
                ("basketball", "Manager publication", None), ("badminton", "Unpaid cancellation", 2),
                ("tennis", "Enrollment closed", 1), ("volleyball", "Expired while pending", 2),
                ("padel", "Payment failure and reversal", 2), ("table-tennis", "Cancellation response loss", 1),
                ("squash", "Host verification only", 1),
            ]
            courts = {sport: uuid4() for sport, _, _ in cases}
            identifiers = {sport: uuid4() for sport, _, _ in cases}
            session.add_all(Court(id=courts[sport], venue_id=venue, label=label, kind="court", sport_type=sport)
                            for sport, label, _ in cases)
            session.flush()
            session.add_all(Activity(
                id=identifiers[sport], court_id=courts[sport], sport=sport, minimum_participants=minimum,
                maximum_participants=4, price_minor=5250, confirmation_state="pending",
                enrollment_deadline_at=now + timedelta(days=1), cancellation_deadline_at=now + timedelta(days=1),
                starts_at=now + timedelta(days=2), ends_at=now + timedelta(days=2, hours=1),
            ) for sport, _, minimum in cases if minimum is not None)

        provider = SimulatedPaymentProvider(sessions)
        payment = Payment(sessions, provider)
        methods = {player: payment.register_method(player).id for player in (a, b)}
        admission = EnrollmentAdmission(sessions)

        def join(player, sport, identity=None):
            return admission.join(player, activity_id=identifiers[sport], enrollment_id=identity or uuid4(),
                                  payment_method_id=methods[player])

        join(a, "tennis")
        join(a, "volleyball")
        join(a, "table-tennis", DEVICE_LOSS)
        join(b, "squash", HOST_LOSS)
        EnrollmentRecovery(sessions, payment).run_pass()

        join(a, "padel")
        join(b, "padel")
        simulator = SimulatedPaymentProvider(sessions, decide_charge=lambda request:
            "declined" if request.method_reference == bad_reference else "succeeded", allow_adjustment=lambda _: False)
        with sessions() as session:
            from app.data_access.models import Payment as PaymentRow, PaymentMethod
            bad_reference = session.get_one(PaymentMethod, methods[b]).provider_reference
            attempts = session.execute(select(Enrollment.player_id, PaymentAttempt.id)
                .join(PaymentRow, PaymentRow.enrollment_id == Enrollment.id)
                .join(PaymentAttempt, PaymentAttempt.payment_id == PaymentRow.id)
                .where(Enrollment.activity_id == identifiers["padel"])).all()
        workflow = EnrollmentConfirmation(sessions, Payment(sessions, simulator))
        for _, attempt_id in sorted(attempts, key=lambda member: member.player_id == b):
            workflow.collect(identifiers["padel"], attempt_id)
        EnrollmentRecovery(sessions, Payment(sessions, simulator)).run_pass()

        with sessions.begin() as session:
            now = database_clock(session)
            closed = session.get_one(Activity, identifiers["tennis"])
            if closed.confirmation_state != "confirmed":
                raise RuntimeError("The closed fixture must be confirmed before its deadline")
            closed.enrollment_deadline_at = closed.cancellation_deadline_at = now
            session.get_one(Activity, identifiers["volleyball"]).enrollment_deadline_at = now
        print("Prepared P8.03 disposable manager, two Players and six activity fixtures")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
