import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from secrets import token_hex
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app import main
from app.data_access.models import Activity, ConfirmationRun, Enrollment, Payment, PaymentAdjustment, PaymentAttempt
from app.data_access.notifications import read_notifications
from app.enrollment import compensation
from app.enrollment.charge_dispatch import EnrollmentChargeDispatch
from app.enrollment.compensation import EnrollmentCompensation
from app.enrollment.recovery import EnrollmentRecovery
from app.enrollment.service import EnrollmentAdmission, EnrollmentCancellation
from app.integrations.payment_provider import AdjustmentRejected, PaymentProviderUnavailable, SimulatedPaymentProvider
from app.modules.deadline_scheduler import schedule_recovery
from app.modules.payment import AdjustmentStateRejected, Payment as PaymentModule

from .test_confirmation_outcomes import attempts_for, make_cohort, run_for, services
from .test_enrollment_admission import PAST, Join, actors, publish, snapshot
from .test_sim_provider_ledger import ledger_rows


pytestmark = pytest.mark.postgres


def adjustment_rows(sessions):
    with sessions() as session:
        return session.scalars(select(PaymentAdjustment).order_by(PaymentAdjustment.id)).all()


def recovery_service(sessions, provider=None, *, batch_size=16):
    adapter = provider if provider is not None else SimulatedPaymentProvider(sessions)
    return EnrollmentRecovery(sessions, PaymentModule(sessions, adapter), batch_size=batch_size)


@pytest.fixture
def failed_cohort(make_cohort, postgres_sessions):
    def create(size):
        activity, members = make_cohort(size)
        failed = members[-1]
        failed_method = f"fixture-{failed.join.method}"
        provider = SimulatedPaymentProvider(
            postgres_sessions, decide_charge=lambda request: (
                "declined" if request.method_reference == failed_method else "succeeded"
            ),
        )
        workflow, _ = services(postgres_sessions, provider)
        for member in members:
            workflow.collect(activity, member.attempt_id)
        return activity, members

    return create


def test_full_reversal_reopens_only_after_every_adjustment_and_survivors_join_a_later_run(
    failed_cohort, migrated_database, postgres_sessions,
):
    activity, members = failed_cohort(3)
    original = adjustment_rows(postgres_sessions)
    assert {row.charge_attempt_id for row in original} == {member.attempt_id for member in members[:-1]}
    assert all(row.kind == "reversal" and row.state == "requested" for row in original)
    compensation_service = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )
    with postgres_sessions() as session:
        run_id = run_for(session, activity).id
    compensation_service.advance_run(activity, run_id)
    assert [row.id for row in adjustment_rows(postgres_sessions)] == [row.id for row in original]
    compensation_service.reverse(activity, original[0].id)
    with postgres_sessions() as session:
        assert session.get_one(Activity, activity).confirmation_state == "payment_processing"
        assert run_for(session, activity).settled_at is None

    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions() as session:
        run = run_for(session, activity)
        assert (run.state, run.failure_reason) == ("unsuccessful", "payment_failure")
        assert run.settled_at is not None
        assert session.get_one(Activity, activity).confirmation_state == "pending"
        for member in members[:-1]:
            assert session.get_one(Enrollment, member.join.identity).participation_state == "holding_place"
            assert session.get_one(Payment, member.payment_id).state == "succeeded"
            assert session.get_one(PaymentAttempt, member.attempt_id).provider_reference == f"charge:{member.attempt_id}"
            assert read_notifications(session, member.join.player) == []
        assert session.get_one(Enrollment, members[-1].join.identity).participation_state == "removed_for_payment_failure"
    reversals = [row for row in ledger_rows(migrated_database) if row.kind == "reversal"]
    assert {row.target_charge_key for row in reversals} == {f"charge:{member.attempt_id}" for member in members[:-1]}
    assert all(row.amount_minor == 5250 for row in reversals)
    assert all(row.state == "succeeded" for row in adjustment_rows(postgres_sessions))

    admission = EnrollmentAdmission(postgres_sessions)
    fresh_join = replace(members[-1].join, identity=uuid4())
    assert fresh_join.submit(admission).created
    with postgres_sessions() as session:
        runs = session.scalars(select(ConfirmationRun).where(ConfirmationRun.activity_id == activity)).all()
        assert {run.state for run in runs} == {"collecting", "unsuccessful"}
        new_run = next(run for run in runs if run.state == "collecting")
        payments = session.scalars(select(Payment).where(Payment.confirmation_run_id == new_run.id)).all()
        assert {payment.enrollment_id: payment.sequence_no for payment in payments} == {
            members[0].join.identity: 2, members[1].join.identity: 2, fresh_join.identity: 1,
        }
    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions() as session:
        assert session.get_one(Activity, activity).confirmation_state == "confirmed"
        for member in members:
            notices = read_notifications(session, member.join.player)
            assert [row.type for row in notices] == (
                ["activity_confirmed", "payment_failed"] if member == members[-1] else ["activity_confirmed"]
            )


@pytest.mark.parametrize("cutoff", ["equal", "past"])
def test_settlement_at_or_after_cutoff_cancels_without_reopening(
    failed_cohort, postgres_sessions, monkeypatch, cutoff,
):
    activity, (paid, failed) = failed_cohort(2)
    reversal, = adjustment_rows(postgres_sessions)
    if cutoff == "equal":
        def exact_cutoff(session):
            return session.scalar(select(Activity.enrollment_deadline_at).where(Activity.id == activity))

        monkeypatch.setattr(compensation, "database_clock", exact_cutoff)
    else:
        with postgres_sessions.begin() as session:
            session.get_one(Activity, activity).enrollment_deadline_at = PAST
    service = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )
    service.reverse(activity, reversal.id)
    with postgres_sessions() as session:
        row = session.get_one(Activity, activity)
        run = run_for(session, activity)
        assert row.confirmation_state == "cancelled"
        assert run.state == "unsuccessful" and run.settled_at >= row.enrollment_deadline_at
        assert session.get_one(Enrollment, paid.join.identity).participation_state == "cancelled_by_activity"
        assert session.get_one(Enrollment, failed.join.identity).participation_state == "removed_for_payment_failure"


@pytest.mark.parametrize("failure_point", ["before_effect", "after_commit"])
def test_temporary_adjustment_failure_recovers_same_key_with_new_instances(
    failed_cohort, migrated_database, postgres_sessions, failure_point,
):
    activity, _ = failed_cohort(2)
    reversal, = adjustment_rows(postgres_sessions)

    def temporary_failure(_request):
        raise TimeoutError("private fixture provider diagnostic")

    class LostResponse(SimulatedPaymentProvider):
        def reverse(self, request):
            super().reverse(request)
            raise PaymentProviderUnavailable("Adjustment outcome is unknown")

    provider = (
        SimulatedPaymentProvider(postgres_sessions, allow_adjustment=temporary_failure)
        if failure_point == "before_effect" else LostResponse(postgres_sessions)
    )
    recovery_service(postgres_sessions, provider).run_pass()
    pending, = adjustment_rows(postgres_sessions)
    assert (pending.id, pending.state, pending.completed_at, pending.last_error_code) == (
        reversal.id, "resolving", None, None,
    )
    before = [row for row in ledger_rows(migrated_database) if row.kind == "reversal"]
    assert len(before) == (failure_point == "after_commit")
    recovery_service(postgres_sessions).run_pass()
    after, = [row for row in ledger_rows(migrated_database) if row.kind == "reversal"]
    assert after.operation_key == f"reversal:{reversal.id}"
    if before:
        assert after == before[0]
    completed, = adjustment_rows(postgres_sessions)
    assert (completed.id, completed.state, completed.provider_reference) == (reversal.id, "succeeded", after.operation_key)
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "unsuccessful"


def test_needs_attention_is_parked_until_explicit_resume(failed_cohort, migrated_database, postgres_sessions, caplog):
    activity, _ = failed_cohort(2)
    reversal, = adjustment_rows(postgres_sessions)
    invocations = []

    def reject(request):
        invocations.append(request.operation_key)
        return False

    recovery = recovery_service(postgres_sessions, SimulatedPaymentProvider(postgres_sessions, allow_adjustment=reject))
    recovery.run_pass()
    recovery.run_pass()
    assert invocations == [f"reversal:{reversal.id}"]
    parked, = adjustment_rows(postgres_sessions)
    assert (parked.id, parked.state, parked.last_error_code, parked.completed_at) == (
        reversal.id, "needs_attention", "provider_rejected", None,
    )
    assert "code=provider_rejected" in caplog.text
    assert invocations[0] not in caplog.text
    with postgres_sessions() as session:
        assert run_for(session, activity).settled_at is None
        assert session.get_one(Activity, activity).confirmation_state == "payment_processing"
    service = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )
    with pytest.raises(AdjustmentStateRejected):
        service.reverse(activity, reversal.id)
    service.reverse(activity, reversal.id, resume=True)
    record, = (row for row in ledger_rows(migrated_database) if row.kind == "reversal")
    assert record.operation_key == invocations[0]
    completed, = adjustment_rows(postgres_sessions)
    assert completed.state == "succeeded" and completed.last_error_code is None


@pytest.mark.parametrize("kind", ["reversal", "refund"])
def test_stale_failure_cannot_park_a_resumed_adjustment_after_provider_response_loss(
    failed_cohort, make_cohort, migrated_database, postgres_sessions, kind,
):
    if kind == "reversal":
        activity, _ = failed_cohort(2)
        deliver = EnrollmentCompensation.reverse
    else:
        activity, (member,) = make_cohort(1)
        workflow, _ = services(postgres_sessions)
        workflow.collect(activity, member.attempt_id)
        EnrollmentCancellation(postgres_sessions).cancel(member.join.player, member.join.identity)
        deliver = EnrollmentCompensation.refund
    adjustment, = adjustment_rows(postgres_sessions)
    entered, release = Event(), Event()

    class DelayedFailure(SimulatedPaymentProvider):
        def _adjust(self, request, *, expected_kind):
            assert request.kind == expected_kind == kind
            entered.set()
            assert release.wait(12), "Test did not release the older failure"
            raise AdjustmentRejected("provider_rejected")

    class LostResponse(SimulatedPaymentProvider):
        def _adjust(self, request, *, expected_kind):
            super()._adjust(request, expected_kind=expected_kind)
            raise PaymentProviderUnavailable("Adjustment outcome is unknown")

    original = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, DelayedFailure(postgres_sessions)),
    )
    hard_failure = EnrollmentCompensation(
        postgres_sessions, PaymentModule(
            postgres_sessions, SimulatedPaymentProvider(postgres_sessions, allow_adjustment=lambda _request: False),
        ),
    )
    resumed = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, LostResponse(postgres_sessions)),
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(deliver, original, activity, adjustment.id)
        try:
            assert entered.wait(8)
            deliver(hard_failure, activity, adjustment.id)
            assert adjustment_rows(postgres_sessions)[0].state == "needs_attention"
            with pytest.raises(PaymentProviderUnavailable):
                deliver(resumed, activity, adjustment.id, resume=True)
            assert adjustment_rows(postgres_sessions)[0].state == "resolving"
        finally:
            release.set()
        waiting.result(timeout=10)
    assert adjustment_rows(postgres_sessions)[0].state == "resolving"
    recovery_service(postgres_sessions).run_pass()
    completed, = adjustment_rows(postgres_sessions)
    assert (completed.id, completed.state) == (adjustment.id, "succeeded")
    operation, = [row for row in ledger_rows(migrated_database) if row.kind == kind]
    assert operation.operation_key == f"{kind}:{adjustment.id}"


@pytest.mark.parametrize("charge_wins", [False, True])
def test_expired_recovery_reconciles_in_flight_charge_and_suppresses_unprepared_work(
    make_cohort, migrated_database, postgres_sessions, charge_wins,
):
    activity, (possibly_paid, never_sent) = make_cohort(2)
    delayed = []

    class InterruptedCharge(SimulatedPaymentProvider):
        def submit_charge(self, request):
            delayed.append(request)
            if charge_wins:
                super().submit_charge(request)
            raise PaymentProviderUnavailable("Charge outcome is unknown")

    provider = InterruptedCharge(postgres_sessions)
    dispatch = EnrollmentChargeDispatch(postgres_sessions, PaymentModule(postgres_sessions, provider))
    with pytest.raises(PaymentProviderUnavailable):
        dispatch.dispatch(activity, possibly_paid.attempt_id)
    with postgres_sessions.begin() as session:
        session.get_one(Activity, activity).enrollment_deadline_at = PAST
        run_id = run_for(session, activity).id

    fresh = SimulatedPaymentProvider(postgres_sessions)
    service = EnrollmentCompensation(postgres_sessions, PaymentModule(postgres_sessions, fresh))
    service.advance_run(activity, run_id)
    with postgres_sessions() as session:
        assert run_for(session, activity).settled_at is None
        assert session.get_one(PaymentAttempt, possibly_paid.attempt_id).state == "in_flight"
        assert session.get_one(Payment, possibly_paid.payment_id).state == "stopping"
        ready, = attempts_for(session, never_sent)
        assert ready.state == "suppressed" and ready.dispatch_started_at is None

    recovery = recovery_service(postgres_sessions)
    recovery.run_pass()
    recovery.run_pass()
    old_charge = fresh.submit_charge(delayed[0])
    assert old_charge.outcome == ("succeeded" if charge_wins else "suppressed")
    rows = ledger_rows(migrated_database)
    assert len(rows) == (2 if charge_wins else 1)
    assert all(row.operation_key != f"charge:{never_sent.attempt_id}" for row in rows)
    if charge_wins:
        reversal, = [row for row in rows if row.kind == "reversal"]
        assert reversal.target_charge_key == old_charge.provider_reference
        completed, = adjustment_rows(postgres_sessions)
        assert completed.state == "succeeded" and completed.charge_attempt_id == possibly_paid.attempt_id
    with postgres_sessions() as session:
        run = run_for(session, activity)
        assert (run.state, run.failure_reason) == ("unsuccessful", "deadline_expired")
        assert run.settled_at is not None
        assert session.get_one(Activity, activity).confirmation_state == "cancelled"
        for member in (possibly_paid, never_sent):
            assert session.get_one(Enrollment, member.join.identity).participation_state == "cancelled_by_activity"


def test_batch_cursor_advances_past_transiently_unavailable_reversal(failed_cohort, postgres_sessions):
    activity, _ = failed_cohort(3)
    first, second = adjustment_rows(postgres_sessions)

    def fail_first(request):
        if request.operation_key == f"reversal:{first.id}":
            raise TimeoutError("fixture transport detail")
        return True

    recovery = recovery_service(
        postgres_sessions, SimulatedPaymentProvider(postgres_sessions, allow_adjustment=fail_first), batch_size=1,
    )
    recovery.run_pass()
    assert [row.state for row in adjustment_rows(postgres_sessions)] == ["resolving", "requested"]
    recovery.run_pass()
    assert [row.state for row in adjustment_rows(postgres_sessions)] == ["resolving", "succeeded"]
    with postgres_sessions() as session:
        assert run_for(session, activity).settled_at is None
        assert session.get_one(PaymentAdjustment, second.id).completed_at is not None
    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "unsuccessful"


def test_unexpected_failure_does_not_skip_other_reversals_in_the_batch(failed_cohort, postgres_sessions, caplog):
    activity, _ = failed_cohort(3)
    first, _ = adjustment_rows(postgres_sessions)

    def fail_first(request):
        if request.operation_key == f"reversal:{first.id}":
            raise RuntimeError("private fixture provider details")
        return True

    recovery_service(
        postgres_sessions, SimulatedPaymentProvider(postgres_sessions, allow_adjustment=fail_first),
    ).run_pass()
    assert [row.state for row in adjustment_rows(postgres_sessions)] == ["resolving", "succeeded"]
    assert "Enrollment recovery left an operation pending (type=RuntimeError)" in caplog.text
    assert "private fixture provider details" not in caplog.text
    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "unsuccessful"


def test_duplicate_recovery_passes_replay_one_reversal_without_holding_activity_lock(
    failed_cohort, migrated_database, postgres_sessions,
):
    activity, _ = failed_cohort(2)
    reversal, = adjustment_rows(postgres_sessions)
    domain_sessions = []

    class TrackedSession(Session):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            domain_sessions.append(self)

    entered, release = Event(), Event()
    requests = []

    class DelayedReversal(SimulatedPaymentProvider):
        def reverse(self, request):
            assert domain_sessions and all(not session.in_transaction() for session in domain_sessions)
            with migrated_database.begin() as checker:
                checker.execute(select(Activity.id).where(Activity.id == activity)
                                .with_for_update(key_share=True, nowait=True))
            pending, = adjustment_rows(postgres_sessions)
            assert pending.state == "resolving"
            requests.append(request)
            entered.set()
            assert release.wait(12), "Test did not release first reversal"
            return super().reverse(request)

    first = recovery_service(
        sessionmaker(migrated_database, class_=TrackedSession), DelayedReversal(postgres_sessions),
    )
    competing = recovery_service(postgres_sessions)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(first.run_pass)
        try:
            assert entered.wait(8)
            competing.run_pass()
            with postgres_sessions() as session:
                settled = run_for(session, activity).settled_at
                assert settled is not None
        finally:
            release.set()
        waiting.result(timeout=10)
    request, = requests
    result = SimulatedPaymentProvider(postgres_sessions).reverse(request)
    service = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )
    service.apply_outcome(activity, reversal.id, request, "provider_rejected")
    with pytest.raises(AdjustmentStateRejected):
        service.apply_outcome(activity, reversal.id, request, replace(result, provider_reference="different-fixture"))
    completed, = adjustment_rows(postgres_sessions)
    assert completed.state == "succeeded" and completed.completed_at <= settled
    assert len([row for row in ledger_rows(migrated_database) if row.kind == "reversal"]) == 1
    with postgres_sessions() as session:
        assert run_for(session, activity).settled_at == settled


@pytest.mark.parametrize("boundary", ["payment_adjustments", "confirmation_runs", "activities"])
def test_settlement_failure_rolls_back_domain_application_and_reuses_committed_provider_effect(
    failed_cohort, migrated_database, postgres_sessions, boundary,
):
    activity, _ = failed_cohort(2)
    reversal, = adjustment_rows(postgres_sessions)
    before = snapshot(migrated_database)
    service = EnrollmentCompensation(
        postgres_sessions, PaymentModule(postgres_sessions, SimulatedPaymentProvider(postgres_sessions)),
    )

    def fail_after_write(connection, cursor, statement, params, context, executemany):
        if statement.startswith(f"UPDATE {boundary}") and (
            boundary != "payment_adjustments" or "completed_at" in statement
        ):
            raise RuntimeError("Injected settlement failure")

    event.listen(migrated_database, "after_cursor_execute", fail_after_write)
    try:
        with pytest.raises(RuntimeError, match="Injected settlement failure"):
            service.reverse(activity, reversal.id)
    finally:
        event.remove(migrated_database, "after_cursor_execute", fail_after_write)
    assert snapshot(migrated_database) == before
    pending, = adjustment_rows(postgres_sessions)
    assert pending.state == "resolving" and pending.completed_at is None
    ledger_before = ledger_rows(migrated_database)
    assert len([row for row in ledger_before if row.kind == "reversal"]) == 1
    recovery_service(postgres_sessions).run_pass()
    assert ledger_rows(migrated_database) == ledger_before
    assert adjustment_rows(postgres_sessions)[0].state == "succeeded"
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "unsuccessful"
        assert session.get_one(Activity, activity).confirmation_state == "pending"


def test_reversal_intent_and_failed_confirmation_share_one_domain_transaction(
    make_cohort, migrated_database, postgres_sessions,
):
    activity, (paid, failed) = make_cohort(2)
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: (
            "declined" if request.method_reference == f"fixture-{failed.join.method}" else "succeeded"
        ),
    )
    workflow, dispatch = services(postgres_sessions, provider)
    workflow.collect(activity, paid.attempt_id)
    decline = dispatch.dispatch(activity, failed.attempt_id)
    additional = workflow.apply_outcome(activity, failed.attempt_id, decline)
    terminal = dispatch.dispatch(activity, additional)
    before = snapshot(migrated_database)
    ledger_before = ledger_rows(migrated_database)

    def abort_after_intent(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO payment_adjustments"):
            raise RuntimeError("Injected reversal intent failure")

    event.listen(migrated_database, "after_cursor_execute", abort_after_intent)
    try:
        with pytest.raises(RuntimeError, match="Injected reversal intent failure"):
            workflow.apply_outcome(activity, additional, terminal)
    finally:
        event.remove(migrated_database, "after_cursor_execute", abort_after_intent)
    assert snapshot(migrated_database) == before
    assert adjustment_rows(postgres_sessions) == []
    assert ledger_rows(migrated_database) == ledger_before
    workflow.apply_outcome(activity, additional, terminal)
    workflow.apply_outcome(activity, additional, terminal)
    reversal, = adjustment_rows(postgres_sessions)
    assert (reversal.state, reversal.charge_attempt_id) == ("requested", paid.attempt_id)
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "compensating"


@pytest.mark.anyio
async def test_backend_lifespan_recovers_at_startup_periodically_and_shuts_down(
    make_cohort, migrated_database, postgres_sessions, actors, monkeypatch,
):
    first, _ = make_cohort(1)
    monkeypatch.setenv("JWT_SIGNING_SECRET", token_hex(32))
    monkeypatch.setenv("JWT_ISSUER", "lineup.test")
    monkeypatch.setenv("JWT_AUDIENCE", "lineup-mobile.test")
    monkeypatch.setattr(main, "create_database_engine", lambda _url: migrated_database)
    monkeypatch.setattr(main, "schedule_recovery", lambda recovery, sessions: schedule_recovery(
        recovery, sessions, interval=0.02,
    ))

    def state(activity):
        with postgres_sessions() as session:
            return session.get_one(Activity, activity).confirmation_state

    async with main.app.router.lifespan_context(main.app):
        assert state(first) == "confirmed"
        second = publish(migrated_database, actors.courts[1], minimum=1)
        join = Join(actors.players[0], second, uuid4(), actors.methods[0])
        assert join.submit(EnrollmentAdmission(postgres_sessions)).created
        async with asyncio.timeout(5):
            while state(second) != "confirmed":
                await asyncio.sleep(0.01)
    assert not any(task.get_name() == "lineup-enrollment-recovery" for task in asyncio.all_tasks())
