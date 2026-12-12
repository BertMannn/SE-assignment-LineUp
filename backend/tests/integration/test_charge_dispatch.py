from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.data_access.models import Activity, ConfirmationRun, Enrollment, Payment, PaymentAttempt
from app.enrollment import charge_dispatch
from app.enrollment.charge_dispatch import EnrollmentChargeDispatch
from app.enrollment.service import EnrollmentAdmission
from app.integrations.payment_provider import PaymentProviderUnavailable, SimulatedPaymentProvider
from app.modules.payment import ChargeDispatchRejected, Payment as PaymentModule

from .test_enrollment_admission import PAST, Join, actors, publish, snapshot, wait_for_blocked_request
from .test_sim_provider_ledger import ledger_rows


pytestmark = pytest.mark.postgres


@dataclass(frozen=True)
class Cohort:
    activity_id: UUID
    enrollment_id: UUID
    payment_id: UUID
    run_id: UUID
    attempt_id: UUID
    method_reference: str


@pytest.fixture
def cohort(migrated_database, postgres_sessions, actors):
    activity = publish(migrated_database, actors.courts[0], minimum=1, price=0)
    join = Join(actors.players[0], activity, uuid4(), actors.methods[0])
    assert join.submit(EnrollmentAdmission(postgres_sessions)).created
    with postgres_sessions() as session:
        payment = session.scalars(select(Payment)).one()
        attempt = session.scalars(select(PaymentAttempt)).one()
        return Cohort(
            activity, join.identity, payment.id, payment.confirmation_run_id, attempt.id, f"fixture-{join.method}",
        )


def new_dispatch(sessions, provider=None):
    if provider is None:
        provider = SimulatedPaymentProvider(sessions)
    return EnrollmentChargeDispatch(sessions, PaymentModule(sessions, provider))


def assert_in_flight(sessions, cohort):
    with sessions() as session:
        attempt = session.get_one(PaymentAttempt, cohort.attempt_id)
        assert attempt.attempt_no == 1
        assert attempt.state == "in_flight"
        assert attempt.dispatch_started_at is not None
        assert attempt.resolved_at is None and attempt.provider_reference is None
        assert session.get_one(Payment, cohort.payment_id).state == "collecting"
        return attempt.dispatch_started_at


def test_preparation_commits_and_releases_domain_locks_before_provider_invocation(
    migrated_database, postgres_sessions, cohort,
):
    with migrated_database.begin() as connection:
        connection.execute(update(Activity).where(Activity.id == cohort.activity_id).values(price_minor=9000))
    domain_sessions = []

    class TrackedSession(Session):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            domain_sessions.append(self)

    dispatch_sessions = sessionmaker(migrated_database, class_=TrackedSession)

    class InspectingProvider(SimulatedPaymentProvider):
        def submit_charge(self, request):
            assert domain_sessions and all(not session.in_transaction() for session in domain_sessions)
            with migrated_database.begin() as checker:
                # NOWAIT fails if the domain phase still owns the common Activity lock.
                checker.execute(select(Activity.id).where(Activity.id == cohort.activity_id)
                                .with_for_update(key_share=True, nowait=True))
            assert_in_flight(postgres_sessions, cohort)
            assert ledger_rows(migrated_database) == []
            assert request.operation_key == f"charge:{cohort.attempt_id}"
            assert request.amount_minor == 0
            assert request.method_reference == cohort.method_reference
            return super().submit_charge(request)

    outcome = new_dispatch(dispatch_sessions, InspectingProvider(postgres_sessions)).dispatch(
        cohort.activity_id, cohort.attempt_id,
    )
    assert outcome.outcome == "succeeded"
    assert assert_in_flight(postgres_sessions, cohort) <= outcome.decided_at
    row, = ledger_rows(migrated_database)
    assert (row.operation_key, row.amount_minor) == (f"charge:{cohort.attempt_id}", 0)
    activities, enrollments, _, runs, _, _ = snapshot(migrated_database)
    assert activities[0].confirmation_state == "payment_processing"
    assert enrollments[0].participation_state == "holding_place"
    assert runs[0].state == "collecting"


def test_failed_preparation_rolls_back_without_invoking_provider(migrated_database, postgres_sessions, cohort):
    before = snapshot(migrated_database)

    class UnavailableIfCalled(SimulatedPaymentProvider):
        def submit_charge(self, request):
            pytest.fail("Provider was invoked for a failed domain preparation")

    def fail_before_commit(connection, cursor, statement, params, context, executemany):
        if statement.startswith("UPDATE payment_attempts"):
            raise RuntimeError("Injected failure after writing In Flight")

    event.listen(migrated_database, "after_cursor_execute", fail_before_commit)
    try:
        service = new_dispatch(postgres_sessions, UnavailableIfCalled(postgres_sessions))
        with pytest.raises(RuntimeError, match="Injected failure"):
            service.dispatch(cohort.activity_id, cohort.attempt_id)
    finally:
        event.remove(migrated_database, "after_cursor_execute", fail_before_commit)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == []


@pytest.mark.parametrize("failure_point", ["before_effect", "after_commit"])
def test_dispatch_redelivery_recovers_same_attempt_after_an_unknown_outcome(
    migrated_database, postgres_sessions, cohort, failure_point,
):
    def timeout(_request):
        raise TimeoutError("fixture transport detail")

    class LostResponseProvider(SimulatedPaymentProvider):
        def submit_charge(self, request):
            super().submit_charge(request)
            raise PaymentProviderUnavailable("Charge outcome is unknown")

    if failure_point == "before_effect":
        provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=timeout)
    else:
        provider = LostResponseProvider(postgres_sessions)
    with pytest.raises(PaymentProviderUnavailable, match="^Charge outcome is unknown$"):
        new_dispatch(postgres_sessions, provider).dispatch(cohort.activity_id, cohort.attempt_id)
    dispatched_at = assert_in_flight(postgres_sessions, cohort)
    before_replay = ledger_rows(migrated_database)
    assert len(before_replay) == (failure_point == "after_commit")

    fresh_provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=lambda _request: "declined")
    response = new_dispatch(postgres_sessions, fresh_provider).dispatch(cohort.activity_id, cohort.attempt_id)
    assert response.outcome == ("declined" if failure_point == "before_effect" else "succeeded")
    assert assert_in_flight(postgres_sessions, cohort) == dispatched_at
    row, = ledger_rows(migrated_database)
    assert row.operation_key == f"charge:{cohort.attempt_id}"
    if before_replay:
        assert row == before_replay[0]
    assert len(snapshot(migrated_database)[5]) == 1


@pytest.mark.parametrize("obsolete", [
    "wrong_activity", "unknown_attempt", "pending_activity", "confirmed_activity", "cancelled_activity",
    "compensating_run", "terminal_enrollment", "stopping_payment", "resolved_attempt",
    "deadline_equality", "runless_payment", "newer_payment", "newer_attempt", "additional_attempt",
])
def test_rejects_missing_ineligible_and_obsolete_dispatch_without_effects(
    migrated_database, postgres_sessions, cohort, actors, monkeypatch, obsolete,
):
    activity_id, attempt_id = cohort.activity_id, cohort.attempt_id
    with migrated_database.begin() as connection:
        if obsolete == "wrong_activity":
            activity_id = publish(migrated_database, actors.courts[1], state="payment_processing")
        elif obsolete == "unknown_attempt":
            attempt_id = uuid4()
        elif obsolete in {"pending_activity", "confirmed_activity", "cancelled_activity"}:
            connection.execute(update(Activity).where(Activity.id == activity_id).values(
                confirmation_state=obsolete.removesuffix("_activity"),
            ))
        elif obsolete == "compensating_run":
            connection.execute(update(ConfirmationRun).where(ConfirmationRun.id == cohort.run_id).values(
                state="compensating", failure_reason="payment_failure",
            ))
        elif obsolete == "terminal_enrollment":
            connection.execute(update(Enrollment).where(Enrollment.id == cohort.enrollment_id).values(
                participation_state="cancelled_by_activity", ended_at=Enrollment.accepted_at,
            ))
        elif obsolete == "stopping_payment":
            connection.execute(update(Payment).where(Payment.id == cohort.payment_id).values(state="stopping"))
        elif obsolete == "resolved_attempt":
            connection.execute(update(PaymentAttempt).where(PaymentAttempt.id == attempt_id).values(
                state="suppressed", resolved_at=PaymentAttempt.created_at,
            ))
        elif obsolete == "deadline_equality":
            def at_cutoff(session):
                return session.scalar(select(Activity.enrollment_deadline_at).where(Activity.id == activity_id))

            monkeypatch.setattr(charge_dispatch, "database_clock", at_cutoff)
        elif obsolete == "runless_payment":
            connection.execute(update(Payment).where(Payment.id == cohort.payment_id).values(confirmation_run_id=None))
        elif obsolete == "newer_payment":
            connection.execute(Payment.__table__.insert(), {
                "id": uuid4(), "enrollment_id": cohort.enrollment_id, "sequence_no": 2,
                "state": "queued", "amount_minor": 0, "created_at": PAST,
            })
        else:
            second = uuid4()
            connection.execute(PaymentAttempt.__table__.insert(), {
                "id": second, "payment_id": cohort.payment_id, "attempt_no": 2,
                "state": "ready", "created_at": PAST,
            })
            if obsolete == "additional_attempt":
                attempt_id = second
    before = snapshot(migrated_database)
    with pytest.raises(ChargeDispatchRejected):
        new_dispatch(postgres_sessions).dispatch(activity_id, attempt_id)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == []


def test_dispatch_rechecks_live_deadline_after_waiting_for_activity_lock(migrated_database, postgres_sessions, cohort):
    with migrated_database.begin() as connection:
        cutoff = connection.scalar(text("SELECT clock_timestamp() + interval '2 seconds'"))
        connection.execute(update(Activity).where(Activity.id == cohort.activity_id).values(
            enrollment_deadline_at=cutoff,
        ))
    before = snapshot(migrated_database)
    service = new_dispatch(postgres_sessions)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with migrated_database.begin() as blocker:
            blocker.execute(select(Activity.id).where(Activity.id == cohort.activity_id).with_for_update(key_share=True))
            pid = blocker.scalar(text("SELECT pg_backend_pid()"))
            waiting = pool.submit(service.dispatch, cohort.activity_id, cohort.attempt_id)
            wait_for_blocked_request(blocker, pid)
            assert blocker.scalar(text("SELECT clock_timestamp()")) < cutoff
            blocker.execute(text("SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (:cutoff - clock_timestamp()))))"),
                            {"cutoff": cutoff})
        with pytest.raises(ChargeDispatchRejected):
            waiting.result(timeout=10)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == []


def test_stopped_resolution_can_suppress_a_prepared_charge_before_delayed_submission(
    migrated_database, postgres_sessions, cohort,
):
    authorized, release = Event(), Event()

    class DelayedProvider(SimulatedPaymentProvider):
        def submit_charge(self, request):
            authorized.set()
            assert release.wait(12), "Test did not release the delayed submission"
            return super().submit_charge(request)

    dispatch = new_dispatch(postgres_sessions, DelayedProvider(postgres_sessions))
    recovery = new_dispatch(postgres_sessions)
    with ThreadPoolExecutor(max_workers=1) as pool:
        delayed = pool.submit(dispatch.dispatch, cohort.activity_id, cohort.attempt_id)
        try:
            assert authorized.wait(8)
            assert_in_flight(postgres_sessions, cohort)
            with pytest.raises(ChargeDispatchRejected, match="no stop decision"):
                recovery.resolve_stopped(cohort.activity_id, cohort.attempt_id)
            assert ledger_rows(migrated_database) == []
            with migrated_database.begin() as connection:
                connection.execute(update(Activity).where(Activity.id == cohort.activity_id).values(
                    enrollment_deadline_at=PAST,
                ))
            with pytest.raises(ChargeDispatchRejected):
                recovery.dispatch(cohort.activity_id, cohort.attempt_id)
            suppressed = recovery.resolve_stopped(cohort.activity_id, cohort.attempt_id)
        finally:
            release.set()
        assert delayed.result(timeout=10) == suppressed
    assert suppressed.outcome == "suppressed"
    with postgres_sessions() as session:
        assert session.get_one(Activity, cohort.activity_id).confirmation_state == "cancelled"
        assert session.get_one(PaymentAttempt, cohort.attempt_id).state == "in_flight"
        assert session.get_one(Payment, cohort.payment_id).state == "stopping"
    row, = ledger_rows(migrated_database)
    assert row.outcome == "suppressed"


def test_stopped_resolution_returns_the_charge_that_already_committed(migrated_database, postgres_sessions, cohort):
    service = new_dispatch(postgres_sessions)
    with pytest.raises(ChargeDispatchRejected):
        service.resolve_stopped(cohort.activity_id, cohort.attempt_id)
    charged = service.dispatch(cohort.activity_id, cohort.attempt_id)
    with migrated_database.begin() as connection:
        connection.execute(update(Payment).where(Payment.id == cohort.payment_id).values(state="stopping"))
    assert new_dispatch(postgres_sessions).resolve_stopped(cohort.activity_id, cohort.attempt_id) == charged
    assert charged.outcome == "succeeded"
    row, = ledger_rows(migrated_database)
    assert row.outcome == "succeeded"
