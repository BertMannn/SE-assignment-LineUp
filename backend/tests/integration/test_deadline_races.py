from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text, update

from app.activity.service import lock_activity_for_enrollment
from app.data_access.database import create_session_factory
from app.data_access.models import Activity, Enrollment
from app.enrollment import confirmation, service
from app.enrollment.service import EnrollmentAdmission, EnrollmentCancellation, EnrollmentRejected

from .test_compensation_recovery import adjustment_rows, recovery_service
from .test_confirmation_outcomes import make_cohort, run_for, services
from .test_enrollment_admission import START, actors, request_join, snapshot, wait_for_blocked_request
from .test_sim_provider_ledger import ledger_rows


pytestmark = pytest.mark.postgres


@pytest.fixture
def transition(operation, request, postgres_sessions):
    admission = EnrollmentAdmission(postgres_sessions)
    if operation == "confirm":
        activity, (member,) = request.getfixturevalue("make_cohort")(1)
        workflow, dispatch = services(postgres_sessions)
        result = dispatch.dispatch(activity, member.attempt_id)
        return member.join, lambda: workflow.apply_outcome(activity, member.attempt_id, result)
    join = request.getfixturevalue("request_join")
    if operation == "join":
        return join, lambda: join.submit(admission)
    join.submit(admission)
    return join, lambda: EnrollmentCancellation(postgres_sessions).cancel(join.player, join.identity)


def set_cutoff(engine, activity_id):
    with engine.begin() as connection:
        cutoff = connection.scalar(text("SELECT clock_timestamp() + interval '2 seconds'"))
        connection.execute(update(Activity).where(Activity.id == activity_id).values(
            enrollment_deadline_at=cutoff, cancellation_deadline_at=cutoff,
        ))
    return cutoff


def wait_until_cutoff(connection, cutoff):
    connection.execute(text("SELECT pg_sleep_until(:cutoff)"), {"cutoff": cutoff})
    assert connection.scalar(text("SELECT clock_timestamp()")) >= cutoff


def attempt_at_cutoff(operation, transition_call):
    if operation == "confirm":
        assert transition_call() is None
    else:
        code = "ENROLLMENT_CLOSED" if operation == "join" else "CANCELLATION_DEADLINE_PASSED"
        with pytest.raises(EnrollmentRejected, match=f"^{code}$"):
            transition_call()


@pytest.mark.parametrize("operation", ["join", "confirm", "cancel"])
@pytest.mark.parametrize("timing", ["equality", "lock_wait"])
def test_new_transition_loses_at_equality_or_after_a_real_lock_wait(
    transition, operation, timing, postgres_sessions, migrated_database, monkeypatch,
):
    join, perform = transition
    if timing == "equality":
        deadline = Activity.cancellation_deadline_at if operation == "cancel" else Activity.enrollment_deadline_at
        module = confirmation if operation == "confirm" else service
        monkeypatch.setattr(module, "database_clock", lambda session: session.scalar(
            select(deadline).where(Activity.id == join.activity),
        ))
        before = snapshot(migrated_database)
        attempt_at_cutoff(operation, perform)
    else:
        cutoff = set_cutoff(migrated_database, join.activity)
        before = snapshot(migrated_database)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with migrated_database.begin() as blocker:
                blocker.execute(select(Activity.id).where(Activity.id == join.activity).with_for_update(key_share=True))
                waiting = pool.submit(attempt_at_cutoff, operation, perform)
                wait_for_blocked_request(blocker, blocker.scalar(text("SELECT pg_backend_pid()")))
                assert blocker.scalar(text("SELECT clock_timestamp()")) < cutoff
                wait_until_cutoff(blocker, cutoff)
            waiting.result(timeout=10)

    if operation != "confirm":
        assert snapshot(migrated_database) == before
        assert not adjustment_rows(postgres_sessions)
    else:
        with postgres_sessions() as session:
            activity = session.get_one(Activity, join.activity)
            run = run_for(session, join.activity)
            assert (activity.confirmation_state, run.state, run.failure_reason) == (
                "cancelled", "compensating", "deadline_expired",
            )
            assert session.get_one(Enrollment, join.identity).participation_state == "cancelled_by_activity"
            charge, = ledger_rows(migrated_database)
            assert charge.outcome == "succeeded" and charge.decided_at < activity.enrollment_deadline_at
        assert len(adjustment_rows(postgres_sessions)) == 1


@pytest.mark.parametrize("operation", ["join", "confirm", "cancel"])
@pytest.mark.parametrize("commit", [True, False], ids=["commit", "rollback"])
def test_expiry_waits_for_a_pre_cutoff_guard_and_observes_commit_or_rollback(
    transition, operation, commit, postgres_sessions, migrated_database,
):
    join, perform = transition
    cutoff = set_cutoff(migrated_database, join.activity)
    guard_passed, release = Event(), Event()
    blocker_pids = []
    expiry_sessions = create_session_factory(migrated_database)

    def finish_after_cutoff(session):
        if operation == "confirm":
            assert run_for(session, join.activity).settled_at < cutoff
        else:
            enrolled = session.get_one(Enrollment, join.identity)
            relevant_time = enrolled.ended_at if operation == "cancel" else enrolled.accepted_at
            assert relevant_time < cutoff
        blocker_pids.append(session.scalar(text("SELECT pg_backend_pid()")))
        guard_passed.set()
        assert release.wait(10)
        wait_until_cutoff(session, cutoff)
        if not commit:
            raise RuntimeError("Injected failure after eligible guard")

    def expire():
        with expiry_sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, join.activity)
            service.expire_unconfirmed_activity(session, activity)

    event.listen(postgres_sessions, "before_commit", finish_after_cutoff)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            guarded = pool.submit(perform)
            try:
                assert guard_passed.wait(10)
                expiring = pool.submit(expire)
                with migrated_database.connect() as observer:
                    wait_for_blocked_request(observer, blocker_pids[0])
            finally:
                release.set()
            if commit:
                guarded.result(timeout=10)
            else:
                with pytest.raises(RuntimeError, match="Injected failure after eligible guard"):
                    guarded.result(timeout=10)
            expiring.result(timeout=10)
    finally:
        event.remove(postgres_sessions, "before_commit", finish_after_cutoff)

    recovery_service(expiry_sessions).run_pass()
    with postgres_sessions() as session:
        activity = session.get_one(Activity, join.activity)
        enrollment = session.get(Enrollment, join.identity)
        if operation == "confirm" and commit:
            assert (activity.confirmation_state, run_for(session, join.activity).state) == ("confirmed", "succeeded")
            assert enrollment.participation_state == "holding_place"
            assert adjustment_rows(postgres_sessions) == []
        else:
            assert activity.confirmation_state == "cancelled"
            if operation == "join" and not commit:
                assert enrollment is None
            else:
                expected = "cancelled_by_player" if operation == "cancel" and commit else "cancelled_by_activity"
                assert enrollment.participation_state == expected
            if operation == "confirm":
                assert run_for(session, join.activity).state == "unsuccessful"
                reversal, = adjustment_rows(postgres_sessions)
                assert (reversal.kind, reversal.state) == ("reversal", "succeeded")

    if operation == "join" and commit:
        replay = perform()
        assert not replay.created and replay.details.participation_status == "cancelled_by_activity"
    if operation == "cancel" and commit:
        assert perform().participation_status == "cancelled_by_player"
    if operation == "join" and not commit:
        with pytest.raises(EnrollmentRejected, match="^ACTIVITY_CANCELLED$"):
            perform()


def test_confirmation_decision_ignores_provider_timestamp_after_cutoff(make_cohort, postgres_sessions):
    activity, (member,) = make_cohort(1)
    workflow, dispatch = services(postgres_sessions)
    outcome = dispatch.dispatch(activity, member.attempt_id)
    workflow.apply_outcome(activity, member.attempt_id, replace(outcome, decided_at=START.replace(year=2100)))
    with postgres_sessions() as session:
        assert session.get_one(Activity, activity).confirmation_state == "confirmed"
        assert run_for(session, activity).settled_at < START
