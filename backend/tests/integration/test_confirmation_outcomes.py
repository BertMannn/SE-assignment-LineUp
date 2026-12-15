from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import read_activity_availability
from app.data_access.models import Activity, ConfirmationRun, Enrollment, Payment, PaymentAttempt
from app.data_access.notifications import read_notifications
from app.enrollment import confirmation
from app.enrollment.charge_dispatch import EnrollmentChargeDispatch
from app.enrollment.confirmation import EnrollmentConfirmation
from app.enrollment.service import EnrollmentAdmission
from app.integrations.payment_provider import ChargeResult, PaymentProviderUnavailable, SimulatedPaymentProvider
from app.modules.payment import ChargeDispatchRejected, ChargeOutcomeRejected, Payment as PaymentModule

from .test_enrollment_admission import PAST, Join, actors, publish, reject, snapshot, wait_for_blocked_request
from .test_sim_provider_ledger import ledger_rows


pytestmark = pytest.mark.postgres


@dataclass(frozen=True)
class Member:
    join: Join
    payment_id: UUID
    attempt_id: UUID


@pytest.fixture
def make_cohort(migrated_database, postgres_sessions, actors):
    def create(size):
        activity_id = publish(migrated_database, actors.courts[0], minimum=size)
        admission = EnrollmentAdmission(postgres_sessions)
        joins = [
            Join(player, activity_id, uuid4(), method)
            for player, method in zip(actors.players[:size], actors.methods[:size])
        ]
        for join in joins:
            assert join.submit(admission).created
        with postgres_sessions() as session:
            identities = {
                enrollment_id: (payment_id, attempt_id)
                for enrollment_id, payment_id, attempt_id in session.execute(
                    select(Payment.enrollment_id, Payment.id, PaymentAttempt.id)
                    .join(PaymentAttempt, PaymentAttempt.payment_id == Payment.id)
                )
            }
        return activity_id, [Member(join, *identities[join.identity]) for join in joins]

    return create


def services(sessions, provider=None):
    if provider is None:
        provider = SimulatedPaymentProvider(sessions)
    payment = PaymentModule(sessions, provider)
    return EnrollmentConfirmation(sessions, payment), EnrollmentChargeDispatch(sessions, payment)


def attempts_for(session, member):
    return session.scalars(
        select(PaymentAttempt).where(PaymentAttempt.payment_id == member.payment_id).order_by(PaymentAttempt.attempt_no)
    ).all()


def run_for(session, activity_id):
    return session.scalars(select(ConfirmationRun).where(ConfirmationRun.activity_id == activity_id)).one()


def test_all_cohort_members_must_succeed_before_confirmation(make_cohort, postgres_sessions):
    activity, members = make_cohort(3)
    workflow, _ = services(postgres_sessions)
    for index, member in enumerate(members, start=1):
        result = workflow.collect(activity, member.attempt_id)
        with postgres_sessions() as session:
            attempt, = attempts_for(session, member)
            assert attempt.state == "succeeded"
            assert attempt.provider_reference == result.provider_reference == f"charge:{attempt.id}"
            assert attempt.dispatch_started_at <= attempt.resolved_at
            assert session.get_one(Payment, member.payment_id).state == "succeeded"
            assert session.get_one(Enrollment, member.join.identity).participation_state == "holding_place"
            run = run_for(session, activity)
            state = session.get_one(Activity, activity).confirmation_state
            if index < len(members):
                assert (state, run.state, run.settled_at) == ("payment_processing", "collecting", None)
            else:
                assert (state, run.state, run.settled_at) == ("confirmed", "succeeded", attempt.resolved_at)
            assert run.failure_reason is None
            for recipient in members:
                notices = read_notifications(session, recipient.join.player)
                assert [notice.type for notice in notices] == (
                    ["activity_confirmed"] if index == len(members) else []
                )


def test_one_additional_attempt_is_dispatched_after_commit_with_same_payment_and_method(
    make_cohort, migrated_database, postgres_sessions,
):
    activity, (member,) = make_cohort(1)
    domain_sessions = []
    requests = []

    class TrackedSession(Session):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            domain_sessions.append(self)

    class InspectingProvider(SimulatedPaymentProvider):
        def submit_charge(self, request):
            assert domain_sessions and all(not session.in_transaction() for session in domain_sessions)
            with migrated_database.begin() as checker:
                checker.execute(select(Activity.id).where(Activity.id == activity)
                                .with_for_update(key_share=True, nowait=True))
            with postgres_sessions() as session:
                attempts = attempts_for(session, member)
                assert len(attempts) == len(requests) + 1
                assert attempts[-1].state == "in_flight"
                if requests:
                    assert attempts[0].state == "declined"
                assert read_notifications(session, member.join.player) == []
                assert request.operation_key == f"charge:{attempts[-1].id}"
            requests.append(request)
            return super().submit_charge(request)

    original_key = f"charge:{member.attempt_id}"
    provider = InspectingProvider(
        postgres_sessions, decide_charge=lambda request: "declined" if request.operation_key == original_key else "succeeded",
    )
    workflow, _ = services(sessionmaker(migrated_database, class_=TrackedSession), provider)
    result = workflow.collect(activity, member.attempt_id)
    assert result.outcome == "succeeded"
    original, additional = requests
    assert original.operation_key != additional.operation_key
    assert original.amount_minor == additional.amount_minor == 5250
    assert original.method_reference == additional.method_reference == f"fixture-{member.join.method}"
    with postgres_sessions() as session:
        first, second = attempts_for(session, member)
        assert [(a.attempt_no, a.state) for a in (first, second)] == [(1, "declined"), (2, "succeeded")]
        assert first.resolved_at == second.created_at
        assert second.provider_reference == additional.operation_key
        assert run_for(session, activity).state == "succeeded"
    before = snapshot(migrated_database)
    replay = SimulatedPaymentProvider(postgres_sessions).submit_charge(original)
    assert workflow.apply_outcome(activity, member.attempt_id, replay) is None
    assert snapshot(migrated_database) == before


def test_terminal_decline_releases_once_and_remaining_members_finish_before_compensation(
    make_cohort, migrated_database, postgres_sessions,
):
    activity, (failed, retried, other) = make_cohort(3)
    decline_keys = {f"charge:{failed.attempt_id}", f"charge:{retried.attempt_id}"}
    decline_method = f"fixture-{failed.join.method}"
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: (
            "declined" if request.operation_key in decline_keys or request.method_reference == decline_method
            else "succeeded"
        ),
    )
    workflow, _ = services(postgres_sessions, provider)
    terminal = workflow.collect(activity, failed.attempt_id)
    assert terminal.outcome == "declined"
    with postgres_sessions() as session:
        first, second = attempts_for(session, failed)
        assert [a.state for a in (first, second)] == ["declined", "declined"]
        second_id = second.id
        enrollment = session.get_one(Enrollment, failed.join.identity)
        assert enrollment.participation_state == "removed_for_payment_failure"
        assert enrollment.ended_at == second.resolved_at
        assert session.get_one(Payment, failed.payment_id).state == "failed"
        assert run_for(session, activity).state == "collecting"
        availability = read_activity_availability(session, [activity])[activity]
        assert (availability.participant_count, availability.enrollment_availability) == (2, "payment_processing")
    before = snapshot(migrated_database)
    assert workflow.apply_outcome(activity, second_id, terminal) is None
    with postgres_sessions() as session:
        notice, = read_notifications(session, failed.join.player)
        assert (notice.type, notice.activity_id, notice.created_at) == ("payment_failed", activity, enrollment.ended_at)
        assert read_notifications(session, retried.join.player) == []
    assert snapshot(migrated_database) == before
    reject(EnrollmentAdmission(postgres_sessions), replace(failed.join, identity=uuid4()), "ACTIVITY_PAYMENT_PROCESSING")

    retry_success = workflow.collect(activity, retried.attempt_id)
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "collecting"
    other_success = workflow.collect(activity, other.attempt_id)
    with postgres_sessions() as session:
        run = run_for(session, activity)
        assert (run.state, run.failure_reason, run.settled_at) == ("compensating", "payment_failure", None)
        assert session.get_one(Activity, activity).confirmation_state == "payment_processing"
        for member, result in [(retried, retry_success), (other, other_success)]:
            successful = attempts_for(session, member)[-1]
            assert successful.state == "succeeded"
            assert successful.provider_reference == result.operation_key
            assert session.get_one(Enrollment, member.join.identity).participation_state == "holding_place"
    rows = ledger_rows(migrated_database)
    assert len(rows) == 5
    assert {row.operation_key for row in rows if row.outcome == "succeeded"} == {
        retry_success.operation_key, other_success.operation_key,
    }


@pytest.mark.parametrize("failure_point", ["before_effect", "after_commit"])
def test_uncertain_original_is_redelivered_without_creating_another_attempt(
    make_cohort, migrated_database, postgres_sessions, failure_point,
):
    activity, (member,) = make_cohort(1)

    def timeout(_request):
        raise TimeoutError("fixture transport detail")

    class LostResponse(SimulatedPaymentProvider):
        def submit_charge(self, request):
            super().submit_charge(request)
            raise PaymentProviderUnavailable("Charge outcome is unknown")

    provider = (
        SimulatedPaymentProvider(postgres_sessions, decide_charge=timeout)
        if failure_point == "before_effect" else LostResponse(postgres_sessions)
    )
    workflow, _ = services(postgres_sessions, provider)
    with pytest.raises(PaymentProviderUnavailable):
        workflow.collect(activity, member.attempt_id)
    with postgres_sessions() as session:
        attempt, = attempts_for(session, member)
        assert attempt.state == "in_flight" and attempt.resolved_at is None
        dispatched_at = attempt.dispatch_started_at
    before_replay = ledger_rows(migrated_database)
    assert len(before_replay) == (failure_point == "after_commit")
    fresh, _ = services(postgres_sessions)
    recovered = fresh.collect(activity, member.attempt_id)
    assert recovered.operation_key == f"charge:{member.attempt_id}"
    row, = ledger_rows(migrated_database)
    if before_replay:
        assert row == before_replay[0]
    with postgres_sessions() as session:
        attempt, = attempts_for(session, member)
        assert attempt.state == "succeeded" and attempt.dispatch_started_at == dispatched_at
        assert run_for(session, activity).state == "succeeded"


@pytest.mark.parametrize("delivery", ["same_success", "different_success", "same_decline"])
def test_concurrent_outcomes_are_serialized_by_postgres(
    make_cohort, migrated_database, postgres_sessions, delivery,
):
    activity, members = make_cohort(2 if delivery == "different_success" else 1)
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda _request: "declined" if delivery == "same_decline" else "succeeded",
    )
    workflow, dispatch = services(postgres_sessions, provider)
    first, second = members[0], members[-1]
    original_result = dispatch.dispatch(activity, first.attempt_id)
    other_result = dispatch.dispatch(activity, second.attempt_id) if second != first else original_result
    updated, release = Event(), Event()
    blocker_pid, activity_updates = [], []

    def observe_write(connection, cursor, statement, params, context, executemany):
        if statement.startswith("UPDATE activities"):
            activity_updates.append(statement)
        if statement.startswith("UPDATE payment_attempts") and not updated.is_set():
            blocker_pid.append(connection.connection.driver_connection.info.backend_pid)
            updated.set()
            assert release.wait(12), "Test did not release first outcome application"

    event.listen(migrated_database, "after_cursor_execute", observe_write)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner = pool.submit(workflow.apply_outcome, activity, first.attempt_id, original_result)
            try:
                assert updated.wait(8)
                waiting = pool.submit(workflow.apply_outcome, activity, second.attempt_id, other_result)
                with migrated_database.connect() as observer:
                    wait_for_blocked_request(observer, blocker_pid[0])
                    assert observer.scalar(select(Activity.confirmation_state).where(Activity.id == activity)) == (
                        "payment_processing"
                    )
            finally:
                release.set()
            additional = winner.result(timeout=10)
            assert waiting.result(timeout=10) is None
    finally:
        event.remove(migrated_database, "after_cursor_execute", observe_write)
    with postgres_sessions() as session:
        run = run_for(session, activity)
        if delivery == "same_decline":
            first_attempt, second_attempt = attempts_for(session, first)
            assert (first_attempt.state, second_attempt.state, second_attempt.id) == ("declined", "ready", additional)
            assert (run.state, run.settled_at, len(activity_updates)) == ("collecting", None, 0)
        else:
            assert additional is None
            assert (run.state, len(activity_updates)) == ("succeeded", 1)
            assert session.get_one(Activity, activity).confirmation_state == "confirmed"
            for member in members:
                attempt, = attempts_for(session, member)
                assert attempt.state == "succeeded"
            before = snapshot(migrated_database)
            assert workflow.apply_outcome(activity, first.attempt_id, original_result) is None
            assert snapshot(migrated_database) == before


@pytest.mark.parametrize("incompatible", [
    "wrong_key", "missing_reference", "unknown", "ready", "foreign_activity", "settled_run",
    "wrong_cohort_size", "conflicting_result", "conflicting_reference", "active_suppression",
])
def test_incompatible_outcomes_leave_committed_history_intact(
    make_cohort, migrated_database, postgres_sessions, actors, incompatible,
):
    activity, (member,) = make_cohort(1)
    workflow, dispatch = services(postgres_sessions)
    if incompatible == "ready":
        key = f"charge:{member.attempt_id}"
        result = ChargeResult("succeeded", PAST, key, key)
    else:
        result = dispatch.dispatch(activity, member.attempt_id)
    if incompatible == "wrong_key":
        result = replace(result, operation_key=f"charge:{uuid4()}")
    elif incompatible == "missing_reference":
        result = replace(result, provider_reference=None)
    elif incompatible == "unknown":
        result = replace(result, outcome="unknown")
    elif incompatible == "foreign_activity":
        activity = publish(migrated_database, actors.courts[1], state="payment_processing")
    elif incompatible in {"settled_run", "wrong_cohort_size"}:
        with postgres_sessions.begin() as session:
            if incompatible == "settled_run":
                run = run_for(session, activity)
                run.state = "succeeded"
                run.settled_at = run.started_at
            else:
                session.get_one(Activity, activity).minimum_participants = 2
    elif incompatible in {"conflicting_result", "conflicting_reference"}:
        workflow.apply_outcome(activity, member.attempt_id, result)
        result = (
            replace(result, outcome="declined", provider_reference=None) if incompatible == "conflicting_result"
            else replace(result, provider_reference="different-fixture-charge")
        )
    elif incompatible == "active_suppression":
        result = replace(result, outcome="suppressed", provider_reference=None)
    before = snapshot(migrated_database)
    ledger_before = ledger_rows(migrated_database)
    with pytest.raises(ChargeOutcomeRejected):
        workflow.apply_outcome(activity, member.attempt_id, result)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == ledger_before


@pytest.mark.parametrize("cutoff_case", ["equality", "lock_wait", "already_cancelled"])
def test_all_successful_charges_are_retained_when_the_deadline_prevents_confirmation(
    make_cohort, migrated_database, postgres_sessions, monkeypatch, cutoff_case,
):
    activity, (first, last) = make_cohort(2)
    workflow, dispatch = services(postgres_sessions)
    first_result = workflow.collect(activity, first.attempt_id)
    last_result = dispatch.dispatch(activity, last.attempt_id)
    if cutoff_case == "lock_wait":
        with migrated_database.begin() as connection:
            cutoff = connection.scalar(text("SELECT clock_timestamp() + interval '2 seconds'"))
            connection.execute(update(Activity).where(Activity.id == activity).values(enrollment_deadline_at=cutoff))
        with ThreadPoolExecutor(max_workers=1) as pool:
            with migrated_database.begin() as blocker:
                blocker.execute(select(Activity.id).where(Activity.id == activity).with_for_update(key_share=True))
                pid = blocker.scalar(text("SELECT pg_backend_pid()"))
                waiting = pool.submit(workflow.apply_outcome, activity, last.attempt_id, last_result)
                wait_for_blocked_request(blocker, pid)
                assert blocker.scalar(text("SELECT clock_timestamp()")) < cutoff
                blocker.execute(text(
                    "SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (:cutoff - clock_timestamp()))))"
                ), {"cutoff": cutoff})
            assert waiting.result(timeout=10) is None
    else:
        if cutoff_case == "equality":
            def at_cutoff(session):
                return session.scalar(select(Activity.enrollment_deadline_at).where(Activity.id == activity))

            monkeypatch.setattr(confirmation, "database_clock", at_cutoff)
        else:
            with migrated_database.begin() as connection:
                connection.execute(update(Activity).where(Activity.id == activity).values(
                    confirmation_state="cancelled", enrollment_deadline_at=PAST,
                ))
        assert workflow.apply_outcome(activity, last.attempt_id, last_result) is None
    with postgres_sessions() as session:
        activity_row = session.get_one(Activity, activity)
        run = run_for(session, activity)
        assert activity_row.confirmation_state == "cancelled"
        assert (run.state, run.failure_reason, run.settled_at) == ("compensating", "deadline_expired", None)
        for member, result in [(first, first_result), (last, last_result)]:
            attempt, = attempts_for(session, member)
            assert (attempt.state, attempt.provider_reference) == ("succeeded", result.operation_key)
            assert session.get_one(Payment, member.payment_id).state == "succeeded"
            assert session.get_one(Enrollment, member.join.identity).participation_state == "cancelled_by_activity"
        last_attempt, = attempts_for(session, last)
        assert last_attempt.resolved_at >= activity_row.enrollment_deadline_at
        assert last_result.decided_at < last_attempt.resolved_at


def test_workflow_state_alone_cannot_confirm_without_a_successful_attempt(
    make_cohort, migrated_database, postgres_sessions,
):
    activity, (first, last) = make_cohort(2)
    with postgres_sessions.begin() as session:
        session.get_one(Payment, first.payment_id).state = "succeeded"
    workflow, dispatch = services(postgres_sessions)
    result = dispatch.dispatch(activity, last.attempt_id)
    before = snapshot(migrated_database)
    with pytest.raises(ChargeOutcomeRejected, match="successful charge for every held member"):
        workflow.apply_outcome(activity, last.attempt_id, result)
    assert snapshot(migrated_database) == before


@pytest.mark.parametrize("ordinal", [1, 2])
def test_stopped_resolution_suppresses_an_uncertain_attempt_and_expires_enrollment(
    make_cohort, migrated_database, postgres_sessions, ordinal,
):
    activity, (member,) = make_cohort(1)

    def decline_then_timeout(request):
        if ordinal == 2 and request.operation_key == f"charge:{member.attempt_id}":
            return "declined"
        raise TimeoutError("fixture transport detail")

    provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=decline_then_timeout)
    workflow, _ = services(postgres_sessions, provider)
    with pytest.raises(PaymentProviderUnavailable):
        workflow.collect(activity, member.attempt_id)
    with postgres_sessions.begin() as session:
        attempts = attempts_for(session, member)
        assert len(attempts) == ordinal
        assert attempts[-1].state == "in_flight"
        unresolved = attempts[-1].id
        session.get_one(Activity, activity).enrollment_deadline_at = PAST
    with pytest.raises(ChargeDispatchRejected):
        workflow.collect(activity, unresolved)
    recovered = workflow.resolve_stopped(activity, unresolved)
    assert recovered.outcome == "suppressed"
    with postgres_sessions() as session:
        attempts = attempts_for(session, member)
        assert [attempt.state for attempt in attempts] == ["declined"] * (ordinal - 1) + ["suppressed"]
        assert attempts[-1].id == unresolved
        assert session.get_one(Payment, member.payment_id).state == "stopped"
        enrollment = session.get_one(Enrollment, member.join.identity)
        assert enrollment.participation_state == "cancelled_by_activity"
        assert enrollment.ended_at is not None
        run = run_for(session, activity)
        assert (run.state, run.failure_reason) == ("unsuccessful", "deadline_expired")
        assert run.settled_at is not None
    assert len(ledger_rows(migrated_database)) == ordinal


def test_expiry_preserves_remaining_in_flight_work_and_records_late_definitive_decline(
    make_cohort, migrated_database, postgres_sessions,
):
    activity, (paid, declined) = make_cohort(2)
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: (
            "declined" if request.operation_key == f"charge:{declined.attempt_id}" else "succeeded"
        ),
    )
    workflow, dispatch = services(postgres_sessions, provider)
    paid_result = dispatch.dispatch(activity, paid.attempt_id)
    decline_result = dispatch.dispatch(activity, declined.attempt_id)
    with postgres_sessions.begin() as session:
        session.get_one(Activity, activity).enrollment_deadline_at = PAST
    workflow.apply_outcome(activity, paid.attempt_id, paid_result)
    with postgres_sessions() as session:
        assert run_for(session, activity).state == "compensating"
        unresolved, = attempts_for(session, declined)
        assert unresolved.state == "in_flight"
    assert workflow.resolve_stopped(activity, declined.attempt_id) == decline_result
    with postgres_sessions() as session:
        late_decline, = attempts_for(session, declined)
        assert late_decline.state == "declined"
        assert session.get_one(Payment, declined.payment_id).state == "stopped"
        assert session.get_one(Enrollment, declined.join.identity).participation_state == "cancelled_by_activity"
        success, = attempts_for(session, paid)
        assert success.provider_reference == paid_result.operation_key
        assert run_for(session, activity).settled_at is None
    assert len(ledger_rows(migrated_database)) == 2


@pytest.mark.parametrize(("scenario", "statement_prefix"), [
    ("success", "UPDATE payment_attempts"),
    ("success", "UPDATE activities"),
    ("success", "UPDATE confirmation_runs"),
    ("first_decline", "INSERT INTO payment_attempts"),
    ("second_decline", "UPDATE enrollments"),
    ("second_decline", "UPDATE payments"),
])
def test_outcome_application_failure_rolls_back_domain_writes_and_allows_ledger_replay(
    make_cohort, migrated_database, postgres_sessions, scenario, statement_prefix,
):
    activity, (member,) = make_cohort(1)
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda _request: "succeeded" if scenario == "success" else "declined",
    )
    workflow, dispatch = services(postgres_sessions, provider)
    attempt_id = member.attempt_id
    result = dispatch.dispatch(activity, attempt_id)
    if scenario == "second_decline":
        attempt_id = workflow.apply_outcome(activity, attempt_id, result)
        assert attempt_id is not None
        result = dispatch.dispatch(activity, attempt_id)
    before = snapshot(migrated_database)
    ledger_before = ledger_rows(migrated_database)

    def inject_failure(connection, cursor, statement, params, context, executemany):
        if statement.startswith(statement_prefix):
            raise RuntimeError("Injected outcome application failure")

    event.listen(migrated_database, "after_cursor_execute", inject_failure)
    try:
        with pytest.raises(RuntimeError, match="Injected outcome application failure"):
            workflow.apply_outcome(activity, attempt_id, result)
    finally:
        event.remove(migrated_database, "after_cursor_execute", inject_failure)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == ledger_before
    fresh_workflow, fresh_dispatch = services(postgres_sessions)
    with postgres_sessions() as session:
        assert read_notifications(session, member.join.player) == []
    assert fresh_dispatch.dispatch(activity, attempt_id) == result
    additional = fresh_workflow.apply_outcome(activity, attempt_id, result)
    assert (additional is not None) == (scenario == "first_decline")
    assert snapshot(migrated_database) != before
    assert ledger_rows(migrated_database) == ledger_before
