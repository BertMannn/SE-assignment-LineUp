import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text, update

from app.data_access.models import Activity, Enrollment, Payment, PaymentAdjustment, PaymentAttempt, User
from app.enrollment import service as enrollment_service
from app.enrollment.compensation import EnrollmentCompensation
from app.enrollment.service import EnrollmentAdmission, EnrollmentCancellation, EnrollmentRejected, EnrollmentStatus
from app.integrations.payment_provider import PaymentProviderUnavailable, SimulatedPaymentProvider
from app.modules.payment import AdjustmentStateRejected, ChargeDispatchRejected, Payment as PaymentModule

from .test_compensation_recovery import adjustment_rows, failed_cohort, recovery_service
from .test_confirmation_outcomes import Member, attempts_for, make_cohort, services
from .test_discovery_api import bearer
from .test_enrollment_admission import PAST, Join, actors, publish, request_join, snapshot, wait_for_blocked_request
from .test_enrollment_api import HISTORY, assert_error, detail, put, quiet_api, suspend_recovery
from .test_sim_provider_ledger import ledger_rows


pytestmark = pytest.mark.postgres


def path(enrollment_id):
    return f"{HISTORY}/{enrollment_id}/cancellation"


async def cancel(client, join):
    return await client.post(path(join.identity), json={}, headers=bearer(join.player))


@pytest.fixture
def late_member(actors, migrated_database, postgres_sessions):
    activity = publish(migrated_database, actors.courts[0], state="confirmed")
    join = Join(actors.players[0], activity, uuid4(), actors.methods[0])
    assert join.submit(EnrollmentAdmission(postgres_sessions)).created
    with postgres_sessions() as session:
        payment_id, attempt_id = session.execute(
            select(Payment.id, PaymentAttempt.id).join(PaymentAttempt, PaymentAttempt.payment_id == Payment.id)
        ).one()
    return Member(join, payment_id, attempt_id)


@pytest.mark.anyio
async def test_cancel_pending_releases_place_and_keeps_history(quiet_api, request_join, migrated_database):
    accepted = await put(quiet_api, request_join)
    assert accepted.status_code == 201
    result = await cancel(quiet_api, request_join)
    assert result.status_code == 200
    row = result.json()["data"]
    assert row == await detail(quiet_api, request_join)
    assert (row["participation_status"], row["cancellation_allowed"]) == ("cancelled_by_player", False)
    assert row["accepted_at"] == accepted.json()["data"]["accepted_at"] and row["ended_at"].endswith("Z")
    assert row["payment"] == {"status": "pending", "adjustment": None}
    activity = row["activity"]
    assert (activity["confirmation_status"], activity["enrollment_availability"]) == ("pending", "available")
    assert (activity["participant_count"], activity["remaining_capacity"]) == (0, activity["maximum_participants"])
    assert (await cancel(quiet_api, request_join)).json() == result.json()
    assert snapshot(migrated_database)[3:] == ([], [], [])
    assert ledger_rows(migrated_database) == []
    notifications = await quiet_api.get("/api/v1/me/notifications", headers=bearer(request_join.player))
    assert notifications.json() == {"data": []}


@pytest.mark.anyio
async def test_simultaneous_paid_cancellations_refund_once_and_keep_confirmed_below_minimum(
    quiet_api, make_cohort, migrated_database, postgres_sessions,
):
    activity, members = make_cohort(2)
    workflow, _ = services(postgres_sessions)
    for member in members:
        workflow.collect(activity, member.attempt_id)
    join = members[0].join
    with postgres_sessions.begin() as session:
        row = session.get_one(Activity, activity)
        row.maximum_participants = row.minimum_participants
    assert (await detail(quiet_api, join))["activity"]["enrollment_availability"] == "full"
    first, duplicate = await asyncio.gather(cancel(quiet_api, join), cancel(quiet_api, join))
    assert first.status_code == duplicate.status_code == 200
    assert first.json() == duplicate.json()
    view = first.json()["data"]
    assert view["payment"] == {"status": "processing", "adjustment": {"kind": "refund", "status": "requested"}}
    assert view["activity"]["participant_count"] == 1
    assert view["activity"]["remaining_capacity"] == 1
    assert view["activity"]["enrollment_availability"] == "available"
    assert view["activity"]["confirmation_status"] == "confirmed"
    requested, = adjustment_rows(postgres_sessions)
    assert requested.charge_attempt_id == members[0].attempt_id

    with postgres_sessions.begin() as session:
        session.get_one(Activity, activity).cancellation_deadline_at = PAST
    recovery_service(postgres_sessions).run_pass()
    result = await cancel(quiet_api, join)
    assert result.status_code == 200
    assert result.json()["data"]["ended_at"] == view["ended_at"]
    assert result.json()["data"]["payment"] == {
        "status": "refunded", "adjustment": {"kind": "refund", "status": "succeeded"},
    }
    assert not any(key in result.text for key in ("provider_reference", "charge:", "refund:", str(requested.id)))
    assert_refund(migrated_database, requested.id, members[0].attempt_id)


def assert_refund(engine, adjustment_id, attempt_id, *, amount_minor=5250):
    refund, = [operation for operation in ledger_rows(engine) if operation.kind == "refund"]
    assert (refund.operation_key, refund.target_charge_key, refund.amount_minor) == (
        f"refund:{adjustment_id}", f"charge:{attempt_id}", amount_minor,
    )


@pytest.mark.anyio
async def test_committed_cancellation_wakes_runtime_refund_recovery(client, make_cohort, postgres_sessions):
    activity, (member,) = make_cohort(1)
    workflow, _ = services(postgres_sessions)
    workflow.collect(activity, member.attempt_id)
    response = await cancel(client, member.join)
    assert response.status_code == 200 and response.json()["data"]["payment"]["status"] == "processing"
    timeout = monotonic() + 8
    while monotonic() < timeout:
        row = await detail(client, member.join)
        if row["payment"]["status"] == "refunded":
            assert row["participation_status"] == "cancelled_by_player"
            return
        await asyncio.sleep(0.05)
    pytest.fail("The committed refund did not complete before the periodic recovery interval")


@pytest.mark.anyio
@pytest.mark.parametrize(("case", "status", "code"), [
    ("anonymous", 401, "AUTH_REQUIRED"), ("expired", 401, "INVALID_TOKEN"), ("missing_account", 401, "INVALID_TOKEN"),
    ("manager", 403, "ROLE_FORBIDDEN"), ("changed_role", 403, "ROLE_FORBIDDEN"),
    ("other_player", 404, "ENROLLMENT_NOT_FOUND"), ("absent", 404, "ENROLLMENT_NOT_FOUND"),
])
async def test_cancellation_requires_authenticated_current_owner(
    quiet_api, request_join, actors, postgres_sessions, migrated_database, case, status, code,
):
    assert (await put(quiet_api, request_join)).status_code == 201
    if case == "changed_role":
        with postgres_sessions.begin() as session:
            owner = session.get_one(User, request_join.player)
            owner.role = "venue_manager"
            owner.authorized_venue_id = actors.venue
    headers = {
        "anonymous": {}, "expired": bearer(request_join.player, expired=True), "missing_account": bearer(uuid4()),
        "manager": bearer(actors.manager), "other_player": bearer(actors.players[1]),
    }.get(case, bearer(request_join.player))
    before = snapshot(migrated_database)
    enrollment_id = uuid4() if case == "absent" else request_join.identity
    response = await quiet_api.post(path(enrollment_id), json={}, headers=headers)
    assert_error(response, status, code)
    if status == 401:
        assert response.headers["WWW-Authenticate"].startswith("Bearer")
    assert snapshot(migrated_database) == before


@pytest.mark.anyio
@pytest.mark.parametrize(("identifier", "body", "status"), [
    ("canonical", b"", 422), ("canonical", b"null", 422), ("canonical", b"[]", 422),
    ("canonical", b'{"unexpected": true}', 422), ("canonical", b"{", 400),
    ("invalid", b"{}", 422), ("upper", b"{}", 422),
])
async def test_cancellation_validates_body_and_identifier(
    quiet_api, request_join, migrated_database, identifier, body, status,
):
    assert (await put(quiet_api, request_join)).status_code == 201
    identity = {"canonical": request_join.identity, "invalid": "invalid", "upper": "AAAAAAAA-AAAA-4AAA-AAAA-AAAAAAAAAAAA"}
    before = snapshot(migrated_database)
    response = await quiet_api.post(
        path(identity[identifier]), content=body,
        headers={**bearer(request_join.player), "Content-Type": "application/json"},
    )
    assert_error(response, status, "MALFORMED_JSON" if status == 400 else "VALIDATION_ERROR")
    assert snapshot(migrated_database) == before


@pytest.mark.anyio
@pytest.mark.parametrize(("case", "code"), [
    ("deadline", "CANCELLATION_DEADLINE_PASSED"), ("processing", "ACTIVITY_PAYMENT_PROCESSING"),
    ("removed_for_payment_failure", "ENROLLMENT_NOT_CANCELLABLE"),
    ("cancelled_by_activity", "ENROLLMENT_NOT_CANCELLABLE"), ("expired_pending", "ENROLLMENT_NOT_CANCELLABLE"),
])
async def test_cancellation_rejection_preserves_state(
    quiet_api, request_join, actors, postgres_sessions, migrated_database, case, code,
):
    assert (await put(quiet_api, request_join)).status_code == 201
    if case == "processing":
        for player, method in zip(actors.players[1:], actors.methods[1:]):
            assert (await put(quiet_api, Join(player, request_join.activity, uuid4(), method))).status_code == 201
    else:
        with postgres_sessions.begin() as session:
            activity = session.get_one(Activity, request_join.activity)
            if case == "deadline":
                activity.cancellation_deadline_at = PAST
            elif case == "expired_pending":
                activity.enrollment_deadline_at = PAST
            else:
                enrollment = session.get_one(Enrollment, request_join.identity)
                enrollment.participation_state = case
                enrollment.ended_at = enrollment.accepted_at
    before = snapshot(migrated_database)
    assert_error(await cancel(quiet_api, request_join), 409, code)
    assert snapshot(migrated_database) == before


def test_cancellation_cutoff_is_strict_at_database_instant(request_join, postgres_sessions, monkeypatch):
    request_join.submit(EnrollmentAdmission(postgres_sessions))
    monkeypatch.setattr(enrollment_service, "database_clock", lambda session: session.scalar(
        select(Activity.cancellation_deadline_at).where(Activity.id == request_join.activity),
    ))
    with pytest.raises(EnrollmentRejected, match="^CANCELLATION_DEADLINE_PASSED$"):
        EnrollmentCancellation(postgres_sessions).cancel(request_join.player, request_join.identity)


def test_pre_cutoff_cancellation_can_commit_after_cutoff(request_join, migrated_database, postgres_sessions):
    request_join.submit(EnrollmentAdmission(postgres_sessions))
    with migrated_database.begin() as connection:
        cutoff = connection.scalar(text("SELECT clock_timestamp() + interval '2 seconds'"))
        connection.execute(update(Activity).where(Activity.id == request_join.activity).values(
            cancellation_deadline_at=cutoff,
        ))

    def wait_until_cutoff(session):
        assert session.scalar(select(Enrollment.ended_at)) < cutoff
        session.execute(text("SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (:cutoff - clock_timestamp()))))"),
                        {"cutoff": cutoff})
        assert session.scalar(text("SELECT clock_timestamp()")) >= cutoff

    service = EnrollmentCancellation(postgres_sessions)
    event.listen(postgres_sessions, "before_commit", wait_until_cutoff)
    try:
        result = service.cancel(request_join.player, request_join.identity)
    finally:
        event.remove(postgres_sessions, "before_commit", wait_until_cutoff)
    assert result.ended_at < cutoff
    assert service.cancel(request_join.player, request_join.identity).ended_at == result.ended_at


@pytest.mark.parametrize("change", ["deadline_elapsed", "role_changed"])
def test_cancellation_rechecks_guard_after_postgres_lock_wait(
    request_join, actors, migrated_database, postgres_sessions, change,
):
    request_join.submit(EnrollmentAdmission(postgres_sessions))
    service = EnrollmentCancellation(postgres_sessions)
    if change == "deadline_elapsed":
        with migrated_database.begin() as connection:
            cutoff = connection.scalar(text("SELECT clock_timestamp() + interval '2 seconds'"))
            connection.execute(update(Activity).where(Activity.id == request_join.activity).values(
                cancellation_deadline_at=cutoff,
            ))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with migrated_database.begin() as blocker:
            blocker.execute(select(Activity.id).where(Activity.id == request_join.activity).with_for_update(key_share=True))
            pending = pool.submit(service.cancel, request_join.player, request_join.identity)
            wait_for_blocked_request(blocker, blocker.scalar(text("SELECT pg_backend_pid()")))
            if change == "deadline_elapsed":
                assert blocker.scalar(text("SELECT clock_timestamp() < :cutoff"), {"cutoff": cutoff})
                blocker.execute(text("SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (:cutoff - clock_timestamp()))))"),
                                {"cutoff": cutoff})
                code = "CANCELLATION_DEADLINE_PASSED"
            else:
                blocker.execute(update(User).where(User.id == request_join.player).values(
                    role="venue_manager", authorized_venue_id=actors.venue,
                ))
                code = "ROLE_FORBIDDEN"
        with pytest.raises(EnrollmentRejected, match=f"^{code}$"):
            pending.result(timeout=10)
    assert snapshot(migrated_database)[1][0].participation_state == "holding_place"


def test_queued_late_join_cancellation_after_enrollment_window_closes(late_member, postgres_sessions, migrated_database):
    join = late_member.join
    with postgres_sessions.begin() as session:
        session.get_one(Activity, join.activity).enrollment_deadline_at = PAST
    row = EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
    assert row.activity.confirmation_status == "confirmed" and row.activity.availability.participant_count == 0
    assert row.activity.availability.enrollment_availability == "closed"
    assert (row.participation_status, row.payment.status) == ("cancelled_by_player", "pending")
    _, dispatch = services(postgres_sessions)
    with pytest.raises(ChargeDispatchRejected):
        dispatch.dispatch(join.activity, late_member.attempt_id)
    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions() as session:
        attempt, = attempts_for(session, late_member)
        assert (attempt.state, attempt.dispatch_started_at) == ("suppressed", None)
    assert ledger_rows(migrated_database) == []
    assert adjustment_rows(postgres_sessions) == []


def test_cancellation_preserves_a_prior_reversal(failed_cohort, postgres_sessions, migrated_database):
    _, (paid, _) = failed_cohort(2)
    recovery_service(postgres_sessions).run_pass()
    reversal, = adjustment_rows(postgres_sessions)
    before = ledger_rows(migrated_database)
    join = paid.join
    result = EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
    assert result.activity.confirmation_status == "pending"
    assert result.participation_status == "cancelled_by_player"
    assert result.payment.status == "reversed"
    recorded, = adjustment_rows(postgres_sessions)
    assert (recorded.id, recorded.state) == (reversal.id, "succeeded")
    assert ledger_rows(migrated_database) == before


def test_zero_value_cancellation_refunds_the_original_successful_charge(actors, postgres_sessions, migrated_database):
    activity = publish(migrated_database, actors.courts[0], state="confirmed", price=0)
    join = Join(actors.players[0], activity, uuid4(), actors.methods[0])
    assert join.submit(EnrollmentAdmission(postgres_sessions)).created
    with postgres_sessions() as session:
        attempt_id = session.scalars(select(PaymentAttempt.id)).one()
    workflow, _ = services(postgres_sessions)
    assert workflow.collect(activity, attempt_id).outcome == "succeeded"
    EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
    recovery_service(postgres_sessions).run_pass()
    adjustment, = adjustment_rows(postgres_sessions)
    assert adjustment.state == "succeeded"
    assert_refund(migrated_database, adjustment.id, attempt_id, amount_minor=0)


def test_two_joins_compete_for_place_released_by_uncommitted_cancellation(
    late_member, actors, migrated_database, postgres_sessions,
):
    join = late_member.join
    with postgres_sessions.begin() as session:
        activity = session.get_one(Activity, join.activity)
        activity.minimum_participants = activity.maximum_participants = 1

    cancel_service = EnrollmentCancellation(postgres_sessions)
    admission = EnrollmentAdmission(postgres_sessions)
    replacements = [Join(player, join.activity, uuid4(), method) for player, method in zip(
        actors.players[1:], actors.methods[1:],
    )]
    ready_to_commit, release_commit = Event(), Event()
    pids = []

    def pause_cancellation_commit(session):
        state = session.scalar(select(Enrollment.participation_state).where(Enrollment.id == join.identity))
        if state == "cancelled_by_player" and not ready_to_commit.is_set():
            pids.append(session.scalar(text("SELECT pg_backend_pid()")))
            ready_to_commit.set()
            assert release_commit.wait(10)

    event.listen(postgres_sessions, "before_commit", pause_cancellation_commit)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            cancellation = pool.submit(cancel_service.cancel, join.player, join.identity)
            try:
                assert ready_to_commit.wait(10)
                contenders = [pool.submit(replacement.submit, admission) for replacement in replacements]
                with migrated_database.connect() as observer:
                    wait_for_blocked_request(observer, pids[0])
            finally:
                release_commit.set()
            assert cancellation.result(timeout=10).activity.availability.participant_count == 0
            accepted = []
            rejected = []
            for contender in contenders:
                try:
                    accepted.append(contender.result(timeout=10))
                except EnrollmentRejected as error:
                    rejected.append(error.code)
    finally:
        event.remove(postgres_sessions, "before_commit", pause_cancellation_commit)

    replacement, = accepted
    assert replacement.created
    assert rejected == ["ACTIVITY_FULL"]
    row = EnrollmentStatus(postgres_sessions).get(join.player, join.identity)
    assert row.participation_status == "cancelled_by_player"
    assert row.activity.availability.participant_count == 1
    assert row.activity.availability.remaining_capacity == 0


@pytest.mark.parametrize("provider_outcome", ["suppressed", "succeeded", "declined"])
def test_concurrent_late_charge_delivery_and_cancellation_reconcile_original_key(
    late_member, postgres_sessions, migrated_database, provider_outcome,
):
    join = late_member.join
    submitted, release = Event(), Event()
    effect_committed = provider_outcome != "suppressed"

    class PausedProvider(SimulatedPaymentProvider):
        def submit_charge(self, request):
            try:
                if effect_committed:
                    super().submit_charge(request)
                submitted.set()
                assert release.wait(10)
                if not effect_committed:
                    return super().submit_charge(request)
                raise PaymentProviderUnavailable("Lost a committed charge response")
            finally:
                submitted.set()

    workflow, _ = services(postgres_sessions, PausedProvider(
        postgres_sessions, decide_charge=lambda request: "declined" if provider_outcome == "declined" else "succeeded",
    ))
    with ThreadPoolExecutor(max_workers=1) as pool:
        collecting = pool.submit(workflow.collect, join.activity, late_member.attempt_id)
        try:
            assert submitted.wait(10)
            row = EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
            assert (row.participation_status, row.activity.availability.participant_count) == ("cancelled_by_player", 0)
            assert row.payment.status == "processing"
            recovery_service(postgres_sessions).run_pass()
        finally:
            release.set()
        if effect_committed:
            with pytest.raises(PaymentProviderUnavailable):
                collecting.result(timeout=10)
        else:
            assert collecting.result(timeout=10).outcome == "suppressed"
    row = EnrollmentStatus(postgres_sessions).get(join.player, join.identity)
    assert row.payment.status == ("refunded" if provider_outcome == "succeeded" else "pending")
    with postgres_sessions() as session:
        attempt, = attempts_for(session, late_member)
        assert attempt.state == provider_outcome
    operations = ledger_rows(migrated_database)
    charge, = [operation for operation in operations if operation.kind == "charge"]
    assert charge.operation_key == f"charge:{late_member.attempt_id}"
    if provider_outcome == "succeeded":
        adjustment, = adjustment_rows(postgres_sessions)
        assert_refund(migrated_database, adjustment.id, late_member.attempt_id)
    else:
        assert len(operations) == 1 and charge.outcome == provider_outcome


def test_unknown_stopped_resolution_stays_recoverable(late_member, postgres_sessions, migrated_database):
    join = late_member.join

    class UnknownProvider(SimulatedPaymentProvider):
        def submit_charge(self, request):
            raise PaymentProviderUnavailable("No charge response")

        def resolve_or_suppress_charge(self, request):
            raise PaymentProviderUnavailable("No resolution response")

    provider = UnknownProvider(postgres_sessions)
    workflow, _ = services(postgres_sessions, provider)
    with pytest.raises(PaymentProviderUnavailable):
        workflow.collect(join.activity, late_member.attempt_id)
    EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
    recovery_service(postgres_sessions, provider).run_pass()
    with postgres_sessions() as session:
        attempt, = attempts_for(session, late_member)
        assert attempt.state == "in_flight"
        assert session.get_one(Payment, late_member.payment_id).state == "stopping"
    assert ledger_rows(migrated_database) == []
    recovery_service(postgres_sessions).run_pass()
    assert EnrollmentStatus(postgres_sessions).get(join.player, join.identity).payment.status == "pending"


@pytest.mark.parametrize("winner", ["cancellation", "failure"])
def test_first_terminal_participation_transition_wins_under_real_postgres_contention(
    late_member, postgres_sessions, migrated_database, winner,
):
    join = late_member.join
    workflow, dispatch = services(postgres_sessions, SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: "declined",
    ))
    first = dispatch.dispatch(join.activity, late_member.attempt_id)
    additional = workflow.apply_outcome(join.activity, late_member.attempt_id, first)
    decline = dispatch.dispatch(join.activity, additional)
    service = EnrollmentCancellation(postgres_sessions)
    calls = {
        "cancellation": lambda: service.cancel(join.player, join.identity),
        "failure": lambda: workflow.apply_outcome(join.activity, additional, decline),
    }
    loser = "failure" if winner == "cancellation" else "cancellation"
    written, release = Event(), Event()
    pids = []

    def pause_first_terminal_write(connection, cursor, statement, params, context, executemany):
        if statement.startswith("UPDATE enrollments SET participation_state") and not written.is_set():
            pids.append(connection.connection.driver_connection.info.backend_pid)
            written.set()
            assert release.wait(10)

    event.listen(migrated_database, "after_cursor_execute", pause_first_terminal_write)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first_transition = pool.submit(calls[winner])
            try:
                assert written.wait(10)
                second_transition = pool.submit(calls[loser])
                with migrated_database.connect() as observer:
                    wait_for_blocked_request(observer, pids[0])
            finally:
                release.set()
            first_transition.result(timeout=10)
            if winner == "failure":
                with pytest.raises(EnrollmentRejected, match="^ENROLLMENT_NOT_CANCELLABLE$"):
                    second_transition.result(timeout=10)
            else:
                assert second_transition.result(timeout=10) is None
    finally:
        event.remove(migrated_database, "after_cursor_execute", pause_first_terminal_write)
    row = EnrollmentStatus(postgres_sessions).get(join.player, join.identity)
    assert row.activity.availability.participant_count == 0
    assert (row.participation_status, row.payment.status) == (
        ("cancelled_by_player", "pending") if winner == "cancellation" else ("removed_for_payment_failure", "failed")
    )
    assert adjustment_rows(postgres_sessions) == []


def test_cancellation_suppresses_ready_additional_attempt(late_member, postgres_sessions, migrated_database):
    join = late_member.join
    workflow, dispatch = services(postgres_sessions, SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: "declined",
    ))
    decline = dispatch.dispatch(join.activity, late_member.attempt_id)
    additional = workflow.apply_outcome(join.activity, late_member.attempt_id, decline)
    EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
    with pytest.raises(ChargeDispatchRejected):
        dispatch.dispatch(join.activity, additional)
    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions() as session:
        assert [attempt.state for attempt in attempts_for(session, late_member)] == ["declined", "suppressed"]
    assert len(ledger_rows(migrated_database)) == 1


def test_refund_recovery_reuses_key_on_lost_response_and_concurrent_delivery(
    late_member, postgres_sessions, migrated_database,
):
    join = late_member.join
    workflow, _ = services(postgres_sessions)
    workflow.collect(join.activity, late_member.attempt_id)
    EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)
    adjustment, = adjustment_rows(postgres_sessions)

    class LostRefundResponse(SimulatedPaymentProvider):
        def refund(self, request):
            super().refund(request)
            raise PaymentProviderUnavailable("Lost a committed refund response")

    recovery_service(postgres_sessions, LostRefundResponse(postgres_sessions)).run_pass()
    assert adjustment_rows(postgres_sessions)[0].state == "resolving"
    assert_refund(migrated_database, adjustment.id, late_member.attempt_id)

    both_prepared = Barrier(2, timeout=10)

    class ConcurrentRefunds(SimulatedPaymentProvider):
        def refund(self, request):
            if both_prepared.wait() == 0:
                with migrated_database.begin() as checker:
                    checker.execute(select(Activity.id).where(Activity.id == join.activity)
                                    .with_for_update(key_share=True, nowait=True))
            both_prepared.wait()
            return super().refund(request)

    def deliver():
        worker = EnrollmentCompensation(
            postgres_sessions, PaymentModule(postgres_sessions, ConcurrentRefunds(postgres_sessions)),
        )
        worker.refund(join.activity, adjustment.id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(deliver) for _ in range(2)]
        for future in futures:
            future.result(timeout=15)
    completed, = adjustment_rows(postgres_sessions)
    assert (completed.id, completed.state) == (adjustment.id, "succeeded")
    assert_refund(migrated_database, adjustment.id, late_member.attempt_id)


def test_refund_needs_attention_is_outstanding_until_resumed(late_member, postgres_sessions, migrated_database):
    join = late_member.join
    workflow, _ = services(postgres_sessions)
    workflow.collect(join.activity, late_member.attempt_id)
    service = EnrollmentCancellation(postgres_sessions)
    service.cancel(join.player, join.identity)
    recovery_service(postgres_sessions, SimulatedPaymentProvider(
        postgres_sessions, allow_adjustment=lambda request: False,
    )).run_pass()
    adjustment, = adjustment_rows(postgres_sessions)
    details = service.cancel(join.player, join.identity)
    assert (details.payment.status, details.payment.adjustment.status) == ("processing", "needs_attention")
    recovery_service(postgres_sessions).run_pass()
    worker = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )
    with pytest.raises(AdjustmentStateRejected):
        worker.refund(join.activity, adjustment.id)
    worker.refund(join.activity, adjustment.id, resume=True)
    assert_refund(migrated_database, adjustment.id, late_member.attempt_id)


def test_failed_cancellation_rolls_back_participation_and_refund(late_member, postgres_sessions, migrated_database):
    join = late_member.join
    workflow, _ = services(postgres_sessions)
    workflow.collect(join.activity, late_member.attempt_id)
    before = snapshot(migrated_database)
    ledger_before = ledger_rows(migrated_database)
    service = EnrollmentCancellation(postgres_sessions)

    def fail_commit(session):
        assert session.scalar(select(Enrollment.participation_state)) == "cancelled_by_player"
        assert session.scalar(select(PaymentAdjustment.state)) == "requested"
        raise RuntimeError("commit interrupted")

    event.listen(postgres_sessions, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="commit interrupted"):
            service.cancel(join.player, join.identity)
    finally:
        event.remove(postgres_sessions, "before_commit", fail_commit)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == ledger_before
    assert adjustment_rows(postgres_sessions) == []
    assert service.cancel(join.player, join.identity).participation_status == "cancelled_by_player"
