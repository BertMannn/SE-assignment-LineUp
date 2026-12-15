import asyncio
from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select, update

from app import main
from app.activity.service import lock_activity_for_enrollment
from app.data_access.models import Activity, Enrollment, Payment
from app.data_access.notifications import read_notifications
from app.enrollment.compensation import EnrollmentCompensation
from app.enrollment.service import EnrollmentAdmission, expire_unconfirmed_activity
from app.integrations.payment_provider import PaymentProviderUnavailable, SimulatedPaymentProvider
from app.modules.deadline_scheduler import schedule_recovery
from app.modules.payment import ChargeDispatchRejected, Payment as PaymentModule

from .test_compensation_recovery import adjustment_rows, recovery_service
from .test_confirmation_outcomes import attempts_for, make_cohort, run_for, services
from .test_discovery_api import bearer
from .test_enrollment_admission import PAST, START, Join, actors, publish, request_join, snapshot
from .test_enrollment_api import assert_error, detail, put, quiet_api, suspend_recovery
from .test_publication_api import FIELDS, HOUR, seed_activity
from .test_sim_provider_ledger import ledger_rows


pytestmark = pytest.mark.postgres


def pass_deadline(engine, activity_id):
    with engine.begin() as connection:
        connection.execute(update(Activity).where(Activity.id == activity_id).values(enrollment_deadline_at=PAST))


def test_due_pending_and_legacy_cancelled_enrollments_expire_once(
    request_join, actors, migrated_database, postgres_sessions,
):
    legacy = publish(migrated_database, actors.courts[1])
    legacy_join = Join(actors.players[0], legacy, uuid4(), actors.methods[0])
    admission = EnrollmentAdmission(postgres_sessions)
    for enrollment in (request_join, legacy_join):
        enrollment.submit(admission)
        pass_deadline(migrated_database, enrollment.activity)
    with postgres_sessions.begin() as session:
        session.get_one(Activity, legacy).confirmation_state = "cancelled"

    worker = recovery_service(postgres_sessions, batch_size=1)
    assert worker.run_pass()
    assert worker.run_pass()
    assert not worker.run_pass()
    before_repeat = snapshot(migrated_database)
    for enrollment in (request_join, legacy_join):
        with postgres_sessions() as session:
            row = session.get_one(Enrollment, enrollment.identity)
            assert row.participation_state == "cancelled_by_activity" and row.ended_at > row.accepted_at
            assert session.get_one(Activity, enrollment.activity).confirmation_state == "cancelled"
    assert before_repeat[3:] == ([], [], [])
    assert not worker.run_pass()
    assert snapshot(migrated_database) == before_repeat
    with postgres_sessions() as session:
        notice, = read_notifications(session, request_join.player)
        assert (notice.type, notice.activity_id) == ("activity_cancelled", request_join.activity)


@pytest.mark.anyio
async def test_runtime_expires_pending_activities_at_startup_and_on_periodic_pass(
    request_join, actors, migrated_database, postgres_sessions, monkeypatch,
):
    admission = EnrollmentAdmission(postgres_sessions)
    request_join.submit(admission)
    pass_deadline(migrated_database, request_join.activity)
    monkeypatch.setenv("JWT_SIGNING_SECRET", token_hex(32))
    monkeypatch.setenv("JWT_ISSUER", "lineup.test")
    monkeypatch.setenv("JWT_AUDIENCE", "lineup-mobile.test")
    monkeypatch.setattr(main, "create_database_engine", lambda _url: migrated_database)
    monkeypatch.setattr(main, "schedule_recovery", lambda recovery, sessions: schedule_recovery(
        recovery, sessions, interval=0.02,
    ))

    def participation(join):
        with postgres_sessions() as session:
            return session.get_one(Enrollment, join.identity).participation_state

    async with main.app.router.lifespan_context(main.app):
        assert participation(request_join) == "cancelled_by_activity"
        activity = publish(migrated_database, actors.courts[1])
        later = Join(actors.players[1], activity, uuid4(), actors.methods[1])
        later.submit(admission)
        pass_deadline(migrated_database, activity)
        async with asyncio.timeout(5):
            while participation(later) != "cancelled_by_activity":
                await asyncio.sleep(0.01)


@pytest.mark.parametrize("batch_size", [16, 1], ids=["same_page", "next_page"])
def test_one_failed_expiry_rolls_back_and_does_not_skip_other_due_activities(
    request_join, actors, migrated_database, postgres_sessions, batch_size,
):
    other_activity = publish(migrated_database, actors.courts[1])
    other_join = Join(actors.players[1], other_activity, uuid4(), actors.methods[1])
    admission = EnrollmentAdmission(postgres_sessions)
    first, second = sorted((request_join, other_join), key=lambda join: join.activity)
    for join in (first, second):
        join.submit(admission)
        pass_deadline(migrated_database, join.activity)

    failures = []

    def fail_first(session):
        row = session.identity_map.get(session.identity_key(Activity, first.activity))
        if row is not None and row.confirmation_state == "cancelled":
            session.flush()
            failures.append(row.id)
            raise RuntimeError("Expiry transaction failed after flush")

    worker = recovery_service(postgres_sessions, batch_size=batch_size)
    event.listen(postgres_sessions, "before_commit", fail_first)
    try:
        for attempt in range(2):
            more = worker.run_pass()
            if batch_size == 1:
                assert more
                assert worker.run_pass() is (attempt == 0)
                if attempt == 0:
                    assert not worker.run_pass()
            else:
                assert not more
    finally:
        event.remove(postgres_sessions, "before_commit", fail_first)
    assert failures == [first.activity, first.activity]
    with postgres_sessions() as session:
        assert session.get_one(Activity, first.activity).confirmation_state == "pending"
        assert session.get_one(Enrollment, first.identity).participation_state == "holding_place"
        assert session.get_one(Activity, second.activity).confirmation_state == "cancelled"
        assert session.get_one(Enrollment, second.identity).participation_state == "cancelled_by_activity"
    worker.run_pass()
    with postgres_sessions() as session:
        assert session.get_one(Enrollment, first.identity).participation_state == "cancelled_by_activity"


@pytest.mark.anyio
@pytest.mark.parametrize("publication_succeeds", [True, False], ids=["commit", "conflict_rollback"])
async def test_publication_reuses_expired_processing_slot_and_commits_or_rolls_back_payment_work(
    quiet_api, make_cohort, actors, migrated_database, postgres_sessions, publication_succeeds,
):
    activity, (paid, ready) = make_cohort(2)
    workflow, _ = services(postgres_sessions)
    workflow.collect(activity, paid.attempt_id)
    pass_deadline(migrated_database, activity)
    if not publication_succeeds:
        seed_activity(migrated_database, actors.courts[0], "pending", START,
                      start=START + HOUR, end=START + 2 * HOUR)
    before = snapshot(migrated_database)
    ledger_before = ledger_rows(migrated_database)
    response = await quiet_api.post(
        "/api/v1/activities", headers=bearer(actors.manager),
        json={**FIELDS, "court_id": str(actors.courts[0]), "ends_at": "2099-01-15T14:00:00+01:00"},
    )
    if not publication_succeeds:
        assert_error(response, 409, "COURT_TIME_CONFLICT")
        assert snapshot(migrated_database) == before
        assert adjustment_rows(postgres_sessions) == []
    else:
        assert response.status_code == 201, response.text
        with postgres_sessions() as session:
            assert session.get_one(Activity, UUID(response.json()["data"]["id"])).confirmation_state == "pending"
            assert session.get_one(Activity, activity).confirmation_state == "cancelled"
            assert run_for(session, activity).settled_at is None
            for member in (paid, ready):
                assert session.get_one(Enrollment, member.join.identity).participation_state == "cancelled_by_activity"
            unsent, = attempts_for(session, ready)
            assert (unsent.state, unsent.dispatch_started_at) == ("suppressed", None)
        adjustment, = adjustment_rows(postgres_sessions)
        assert (adjustment.kind, adjustment.state, adjustment.charge_attempt_id) == ("reversal", "requested", paid.attempt_id)
    assert ledger_rows(migrated_database) == ledger_before


@pytest.fixture
def delay_periodic_recovery(monkeypatch):
    monkeypatch.setattr(main, "schedule_recovery", lambda recovery, sessions: schedule_recovery(
        recovery, sessions, interval=600,
    ))


@pytest.fixture
async def publication_wake_api(delay_periodic_recovery, client):
    return client


@pytest.mark.anyio
async def test_publication_commit_wakes_reversal_after_reusing_the_court(
    publication_wake_api, make_cohort, actors, migrated_database, postgres_sessions,
):
    activity, (paid, ready) = make_cohort(2)
    workflow, _ = services(postgres_sessions)
    workflow.collect(activity, paid.attempt_id)
    pass_deadline(migrated_database, activity)

    response = await publication_wake_api.post(
        "/api/v1/activities", headers=bearer(actors.manager),
        json={**FIELDS, "court_id": str(actors.courts[0])},
    )
    assert response.status_code == 201, response.text
    replacement_id = UUID(response.json()["data"]["id"])

    async with asyncio.timeout(8):
        while True:
            with postgres_sessions() as session:
                if run_for(session, activity).state == "unsuccessful":
                    old = session.get_one(Activity, activity)
                    replacement = session.get_one(Activity, replacement_id)
                    assert old.confirmation_state == "cancelled"
                    assert replacement.confirmation_state == "pending"
                    assert replacement.court_id == old.court_id
                    assert (replacement.starts_at, replacement.ends_at) == (old.starts_at, old.ends_at)
                    assert attempts_for(session, ready)[0].state == "suppressed"
                    break
            await asyncio.sleep(0.02)

    adjustment, = adjustment_rows(postgres_sessions)
    reversal, = [operation for operation in ledger_rows(migrated_database) if operation.kind == "reversal"]
    assert adjustment.state == "succeeded"
    assert (reversal.operation_key, reversal.target_charge_key, reversal.amount_minor) == (
        f"reversal:{adjustment.id}", f"charge:{paid.attempt_id}", 5250,
    )


@pytest.mark.anyio
async def test_confirmed_activity_closes_without_reversing_valid_initial_or_late_join_charges(
    quiet_api, make_cohort, actors, migrated_database, postgres_sessions,
):
    activity, (member,) = make_cohort(1)
    workflow, _ = services(postgres_sessions)
    workflow.collect(activity, member.attempt_id)
    late = Join(actors.players[1], activity, uuid4(), actors.methods[1])
    assert (await put(quiet_api, late)).status_code == 201
    pass_deadline(migrated_database, activity)
    worker = recovery_service(postgres_sessions)
    worker.run_pass()
    worker.run_pass()
    response = await detail(quiet_api, late)
    assert response["payment"]["status"] == "successful"
    assert response["activity"]["confirmation_status"] == "confirmed"
    assert response["activity"]["enrollment_availability"] == "closed"
    assert response["activity"]["participant_count"] == 2 and response["cancellation_allowed"]
    new = Join(actors.players[2], activity, uuid4(), actors.methods[2])
    assert_error(await put(quiet_api, new), 409, "ENROLLMENT_CLOSED")
    assert (await put(quiet_api, late)).status_code == 200
    assert {row.kind for row in ledger_rows(migrated_database)} == {"charge"}
    assert len(ledger_rows(migrated_database)) == 2 and adjustment_rows(postgres_sessions) == []


def test_concurrent_expiry_and_recovery_preserve_late_success_failure_history_and_one_reversal(
    make_cohort, migrated_database, postgres_sessions,
):
    activity, (failed, submitted, ready) = make_cohort(3)
    active_provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=lambda request: (
        "declined" if request.method_reference == f"fixture-{failed.join.method}" else "succeeded"
    ))
    workflow, _ = services(postgres_sessions, active_provider)
    assert workflow.collect(activity, failed.attempt_id).outcome == "declined"
    charge_committed, release_charge = Event(), Event()

    class LostCharge(SimulatedPaymentProvider):
        def submit_charge(self, request):
            super().submit_charge(request)
            charge_committed.set()
            assert release_charge.wait(10)
            raise PaymentProviderUnavailable("Lost the provider response")

    class UnknownResolution(SimulatedPaymentProvider):
        def resolve_or_suppress_charge(self, request):
            raise PaymentProviderUnavailable("No definitive outcome")

    collecting, _ = services(postgres_sessions, LostCharge(postgres_sessions))
    with ThreadPoolExecutor(max_workers=1) as pool:
        original = pool.submit(collecting.collect, activity, submitted.attempt_id)
        try:
            assert charge_committed.wait(10)
            pass_deadline(migrated_database, activity)
            recovery_service(postgres_sessions, UnknownResolution(postgres_sessions)).run_pass()
            with postgres_sessions() as session:
                assert session.get_one(Activity, activity).confirmation_state == "cancelled"
                assert session.get_one(Payment, submitted.payment_id).state == "stopping"
                assert run_for(session, activity).state == "compensating"
                assert attempts_for(session, submitted)[0].state == "in_flight"
                assert attempts_for(session, ready)[0].state == "suppressed"
                failed_row = session.get_one(Enrollment, failed.join.identity)
                assert failed_row.participation_state == "removed_for_payment_failure"
                failure_time = failed_row.ended_at
        finally:
            release_charge.set()
        with pytest.raises(PaymentProviderUnavailable):
            original.result(timeout=10)

    resolving = Barrier(2, timeout=10)

    class ConcurrentResolution(SimulatedPaymentProvider):
        def resolve_or_suppress_charge(self, request):
            resolving.wait()
            return super().resolve_or_suppress_charge(request)

    provider = ConcurrentResolution(postgres_sessions, allow_adjustment=lambda _request: False)
    with ThreadPoolExecutor(max_workers=2) as pool:
        workers = [pool.submit(recovery_service(postgres_sessions, provider).run_pass) for _ in range(2)]
        for worker in workers:
            worker.result(timeout=15)
    adjustment, = adjustment_rows(postgres_sessions)
    assert (adjustment.kind, adjustment.state) == ("reversal", "needs_attention")
    assert adjustment.charge_attempt_id == submitted.attempt_id
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "compensating"
        assert session.get_one(Enrollment, failed.join.identity).ended_at == failure_time
        assert session.get_one(Enrollment, submitted.join.identity).participation_state == "cancelled_by_activity"

    _, dispatch = services(postgres_sessions)
    with pytest.raises(ChargeDispatchRejected):
        dispatch.dispatch(activity, ready.attempt_id)
    with postgres_sessions.begin() as session:
        expire_unconfirmed_activity(session, lock_activity_for_enrollment(session, activity))
    compensation = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )
    compensation.reverse(activity, adjustment.id, resume=True)
    recovery_service(postgres_sessions).run_pass()
    records = ledger_rows(migrated_database)
    reversal, = [row for row in records if row.kind == "reversal"]
    assert (reversal.operation_key, reversal.target_charge_key, reversal.amount_minor) == (
        f"reversal:{adjustment.id}", f"charge:{submitted.attempt_id}", 5250,
    )
    assert len(records) == 4
    with postgres_sessions() as session:
        assert session.get_one(Activity, activity).confirmation_state == "cancelled"
        assert run_for(session, activity).state == "unsuccessful"
        assert session.get_one(Enrollment, failed.join.identity).ended_at == failure_time
