from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic, sleep
from uuid import UUID, uuid1, uuid4

import pytest
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.orm import Session

from app.activity.service import read_activity_availability
from app.data_access.activities import database_clock
from app.data_access.models import Activity, Court, Enrollment, PaymentMethod, User, Venue
from app.enrollment.service import AdmissionRequiresPaymentWorkflow, EnrollmentAdmission, EnrollmentRejected
from app.integrations.payment_provider import SimulatedPaymentProvider


pytestmark = pytest.mark.postgres
START = datetime(2099, 1, 15, 11, tzinfo=UTC)
PAST = datetime(2020, 1, 15, tzinfo=UTC)


@dataclass(frozen=True)
class Actors:
    players: tuple[UUID, UUID, UUID]
    methods: tuple[UUID, UUID, UUID]
    alternate_method: UUID
    unregistered_player: UUID
    manager: UUID
    venue: UUID
    courts: tuple[UUID, UUID]


@dataclass(frozen=True)
class Join:
    player: UUID
    activity: UUID
    identity: UUID
    method: UUID

    def submit(self, service):
        return service.join(self.player, activity_id=self.activity, enrollment_id=self.identity,
                            payment_method_id=self.method)


@pytest.fixture
def actors(migrated_database):
    players = uuid4(), uuid4(), uuid4()
    methods = uuid4(), uuid4(), uuid4()
    alternate_method, unregistered_player, manager, venue = (uuid4() for _ in range(4))
    courts = uuid4(), uuid4()
    with Session(migrated_database) as session, session.begin():
        session.add(Venue(id=venue, name="Harbor", location="Odense"))
        session.flush()
        session.add_all([
            *[Court(id=court, venue_id=venue, label=f"Hall {index}", kind="court")
              for index, court in enumerate(courts)],
            *[User(id=actor, email=f"{actor}@example.test", role="player", password_hash="fixture")
              for actor in (*players, unregistered_player)],
            User(id=manager, email="manager-enrollment@example.test", role="venue_manager",
                 password_hash="fixture", authorized_venue_id=venue),
        ])
        session.flush()
        for owner, method in [*zip(players, methods), (players[0], alternate_method)]:
            session.add(PaymentMethod(id=method, player_id=owner, provider_reference=f"fixture-{method}",
                                      registered_at=PAST))
    return Actors(players, methods, alternate_method, unregistered_player, manager, venue, courts)


@pytest.fixture
def service(actors, postgres_sessions):
    return EnrollmentAdmission(postgres_sessions)


def publish(engine, court, *, state="pending", minimum=3, maximum=4, deadline=START):
    activity_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(Activity(
            id=activity_id, court_id=court, sport="badminton", starts_at=START, ends_at=START + timedelta(hours=1),
            enrollment_deadline_at=deadline, cancellation_deadline_at=START, minimum_participants=minimum,
            maximum_participants=maximum, price_minor=5250, confirmation_state=state,
        ))
    return activity_id


@pytest.fixture
def request_join(migrated_database, actors):
    activity = publish(migrated_database, actors.courts[0])
    return Join(actors.players[0], activity, uuid4(), actors.methods[0])


def snapshot(engine):
    with engine.connect() as session:
        return tuple(session.execute(select(table).order_by(table.c.id)).all() for table in (
            Activity.__table__, Enrollment.__table__, PaymentMethod.__table__,
        ))


def reject(service, request, code):
    with pytest.raises(EnrollmentRejected) as failure:
        request.submit(service)
    assert failure.value.code == code
    assert str(failure.value) == code


def test_below_minimum_join_is_persisted_and_visible_through_activity_counts(
    service, request_join, migrated_database, monkeypatch,
):
    def unexpected_provider_call(self):
        pytest.fail("Below-minimum admission invoked the payment provider")

    monkeypatch.setattr(SimulatedPaymentProvider, "register_method", unexpected_provider_call)
    with Session(migrated_database) as session:
        before = database_clock(session)
    accepted = request_join.submit(service)
    with Session(migrated_database) as session:
        after = database_clock(session)
        row = session.get_one(Enrollment, request_join.identity)
        activity = session.get_one(Activity, request_join.activity)
        availability = read_activity_availability(session, [activity.id])[activity.id]
        assert row.player_id == request_join.player
        assert row.payment_method_id == request_join.method
        assert row.participation_state == "holding_place"
        assert row.ended_at is None
        assert row.accepted_at == accepted.enrollment.accepted_at
        assert before <= row.accepted_at <= after
        assert activity.confirmation_state == "pending"
        assert availability.participant_count == 1
        assert availability.remaining_capacity == 3
    assert accepted.created
    assert accepted.enrollment.id == request_join.identity
    assert accepted.enrollment.activity_id == request_join.activity
    assert accepted.enrollment.payment_method_id == request_join.method


@pytest.mark.parametrize(("case", "code"), [
    ("missing_account", "INVALID_TOKEN"), ("manager", "ROLE_FORBIDDEN"),
    ("missing_activity", "ACTIVITY_NOT_FOUND"), ("missing_method", "PAYMENT_METHOD_NOT_FOUND"),
    ("foreign_method", "PAYMENT_METHOD_NOT_FOUND"), ("wrong_uuid_version", "VALIDATION_ERROR"),
])
def test_rejected_new_join_preserves_all_rows(service, request_join, actors, migrated_database, case, code):
    changes = {
        "missing_account": {"player": uuid4()},
        "manager": {"player": actors.manager},
        "missing_activity": {"activity": uuid4()},
        "missing_method": {"method": uuid4()},
        "foreign_method": {"method": actors.methods[1]},
        "wrong_uuid_version": {"identity": uuid1()},
    }
    before = snapshot(migrated_database)
    reject(service, replace(request_join, **changes[case]), code)
    assert snapshot(migrated_database) == before


@pytest.mark.parametrize(("state", "deadline", "code"), [
    ("pending", PAST, "ENROLLMENT_CLOSED"),
    ("cancelled", START, "ACTIVITY_CANCELLED"),
    ("cancelled", PAST, "ACTIVITY_CANCELLED"),
    ("payment_processing", START, "ACTIVITY_PAYMENT_PROCESSING"),
    ("payment_processing", PAST, "ENROLLMENT_CLOSED"),
])
def test_activity_state_and_deadline_rejections(service, actors, migrated_database, state, deadline, code):
    activity = publish(migrated_database, actors.courts[0], state=state, deadline=deadline)
    request = Join(actors.players[0], activity, uuid4(), actors.methods[0])
    before = snapshot(migrated_database)
    reject(service, request, code)
    assert snapshot(migrated_database) == before


def test_full_activity_and_duplicate_have_distinct_rejections(service, request_join, migrated_database, actors):
    request_join.submit(service)
    before = snapshot(migrated_database)
    reject(service, replace(request_join, identity=uuid4()), "ALREADY_ENROLLED")
    assert snapshot(migrated_database) == before

    # A full activity can predate this slice. P6.02 cannot bring it to the threshold.
    with Session(migrated_database) as session, session.begin():
        session.add_all([
            Enrollment(id=uuid4(), activity_id=request_join.activity, player_id=player, payment_method_id=method,
                       participation_state="holding_place", accepted_at=PAST)
            for player, method in zip(actors.players[1:], actors.methods[1:])
        ])
        session.execute(update(Activity).where(Activity.id == request_join.activity).values(maximum_participants=3))
    before = snapshot(migrated_database)
    reject(service, replace(request_join, identity=uuid4()), "ACTIVITY_FULL")
    assert snapshot(migrated_database) == before


@pytest.mark.parametrize("state", ["pending", "confirmed"])
def test_payment_workflow_gate_leaves_all_rows_unchanged(service, actors, migrated_database, state):
    activity = publish(migrated_database, actors.courts[0], state=state, minimum=1 if state == "pending" else 3)
    request = Join(actors.players[0], activity, uuid4(), actors.methods[0])
    before = snapshot(migrated_database)
    with pytest.raises(AdmissionRequiresPaymentWorkflow):
        request.submit(service)
    assert snapshot(migrated_database) == before


@pytest.mark.parametrize("terminal", ["cancelled_by_player", "removed_for_payment_failure", "cancelled_by_activity"])
def test_redelivery_returns_current_terminal_record_before_eligibility_and_fresh_uuid_can_rejoin(
    service, request_join, migrated_database, terminal,
):
    initial = request_join.submit(service)
    replay = request_join.submit(service)
    assert replay == replace(initial, created=False)
    with migrated_database.begin() as connection:
        connection.execute(update(Enrollment).where(Enrollment.id == request_join.identity).values(
            participation_state=terminal, ended_at=initial.enrollment.accepted_at,
        ))
        connection.execute(update(Activity).where(Activity.id == request_join.activity).values(
            confirmation_state="cancelled", enrollment_deadline_at=PAST,
        ))
    expected = replace(replay.enrollment, participation_state=terminal, ended_at=initial.enrollment.accepted_at)
    assert request_join.submit(service).enrollment == expected

    with migrated_database.begin() as connection:
        connection.execute(update(Activity).where(Activity.id == request_join.activity).values(
            confirmation_state="pending", enrollment_deadline_at=START,
        ))
    fresh = replace(request_join, identity=uuid4()).submit(service)
    assert fresh.created and fresh.enrollment.id != initial.enrollment.id
    assert request_join.submit(service).enrollment == expected


def test_identity_conflicts_are_generic_even_before_fresh_eligibility(service, request_join, migrated_database, actors):
    request_join.submit(service)
    before = snapshot(migrated_database)
    for different in (
        replace(request_join, player=actors.players[1]),
        replace(request_join, activity=uuid4()),
        replace(request_join, method=actors.alternate_method),
        replace(request_join, method=uuid4()),
    ):
        reject(service, different, "ENROLLMENT_ID_CONFLICT")
    assert snapshot(migrated_database) == before


def wait_for_blocked_request(connection, blocker_pid):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        if connection.execute(text("""
            SELECT EXISTS (
                SELECT FROM pg_locks WHERE NOT granted AND pid IS NOT NULL AND :pid = ANY(pg_blocking_pids(pid))
            )
        """), {"pid": blocker_pid}).scalar_one():
            return
        sleep(0.01)
    pytest.fail("Expected a PostgreSQL session blocked by the test transaction")


@pytest.mark.parametrize("change", ["deadline_elapsed", "role_changed", "account_deleted"])
def test_join_rechecks_authorization_and_database_clock_after_waiting_for_activity(
    service, request_join, migrated_database, actors, change,
):
    if change == "account_deleted":
        request_join = replace(request_join, player=actors.unregistered_player)
    if change == "deadline_elapsed":
        with migrated_database.begin() as connection:
            cutoff = connection.execute(text("SELECT clock_timestamp() + interval '2 seconds'")).scalar_one()
            connection.execute(update(Activity).where(Activity.id == request_join.activity).values(
                enrollment_deadline_at=cutoff,
            ))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with migrated_database.begin() as blocker:
            blocker.execute(select(Activity.id).where(Activity.id == request_join.activity).with_for_update(key_share=True))
            pid = blocker.execute(text("SELECT pg_backend_pid()")).scalar_one()
            pending = pool.submit(request_join.submit, service)
            wait_for_blocked_request(blocker, pid)
            if change == "deadline_elapsed":
                # The worker is blocked before cutoff. Release its lock only after the database clock passes it.
                assert blocker.execute(text("SELECT clock_timestamp() < :cutoff"), {"cutoff": cutoff}).scalar_one()
                blocker.execute(text("SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (:cutoff - clock_timestamp()))))"),
                                {"cutoff": cutoff})
                code = "ENROLLMENT_CLOSED"
            elif change == "role_changed":
                blocker.execute(update(User).where(User.id == request_join.player).values(
                    role="venue_manager", authorized_venue_id=actors.venue,
                ))
                code = "ROLE_FORBIDDEN"
            else:
                blocker.execute(delete(User).where(User.id == request_join.player))
                code = "INVALID_TOKEN"
        with pytest.raises(EnrollmentRejected, match=f"^{code}$"):
            pending.result(timeout=10)
    assert snapshot(migrated_database)[1] == []


@pytest.fixture
def hold_first_insert(migrated_database):
    inserted = Event()
    release = Event()
    pids = []

    @event.listens_for(migrated_database, "after_cursor_execute")
    def hold(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO enrollments") and not inserted.is_set():
            pids.append(connection.connection.driver_connection.info.backend_pid)
            inserted.set()
            assert release.wait(12), "Test did not release the first enrollment insert"

    try:
        yield inserted, release, pids
    finally:
        event.remove(migrated_database, "after_cursor_execute", hold)


@pytest.mark.parametrize("case", ["match", "different_owner", "different_method", "different_activity", "duplicate", "threshold"])
def test_overlapping_enrollment_requests_serialize_or_resolve_the_uuid(
    service, actors, migrated_database, hold_first_insert, case,
):
    first_activity = publish(migrated_database, actors.courts[0], minimum=2 if case == "threshold" else 3)
    first = Join(actors.players[0], first_activity, uuid4(), actors.methods[0])
    second = first
    if case == "different_owner":
        second = replace(first, player=actors.players[1], method=actors.methods[1])
    elif case == "different_method":
        second = replace(first, method=actors.alternate_method)
    elif case == "different_activity":
        second = replace(first, activity=publish(migrated_database, actors.courts[1]))
    elif case == "duplicate":
        second = replace(first, identity=uuid4())
    elif case == "threshold":
        second = replace(first, player=actors.players[1], method=actors.methods[1], identity=uuid4())
    inserted, release, pids = hold_first_insert

    with ThreadPoolExecutor(max_workers=2) as pool:
        winning = pool.submit(first.submit, service)
        try:
            assert inserted.wait(8)
            competing = pool.submit(second.submit, service)
            with migrated_database.connect() as observer:
                wait_for_blocked_request(observer, pids[0])
        finally:
            release.set()
        accepted = winning.result(timeout=10)
        assert accepted.created
        if case == "match":
            assert competing.result(timeout=10) == replace(accepted, created=False)
        elif case == "threshold":
            with pytest.raises(AdmissionRequiresPaymentWorkflow):
                competing.result(timeout=10)
        else:
            code = "ALREADY_ENROLLED" if case == "duplicate" else "ENROLLMENT_ID_CONFLICT"
            with pytest.raises(EnrollmentRejected, match=f"^{code}$"):
                competing.result(timeout=10)
    activities, enrollments, _ = snapshot(migrated_database)
    assert len(enrollments) == 1
    assert enrollments[0].id == first.identity
    assert all(row.confirmation_state == "pending" for row in activities)


def test_role_change_waits_until_accepted_join_commits(
    service, request_join, migrated_database, actors, hold_first_insert,
):
    def change_role():
        with migrated_database.begin() as connection:
            connection.execute(update(User).where(User.id == request_join.player).values(
                role="venue_manager", authorized_venue_id=actors.venue,
            ))

    inserted, release, pids = hold_first_insert
    with ThreadPoolExecutor(max_workers=2) as pool:
        enrollment = pool.submit(request_join.submit, service)
        try:
            assert inserted.wait(8)
            role_change = pool.submit(change_role)
            with migrated_database.connect() as observer:
                wait_for_blocked_request(observer, pids[0])
        finally:
            release.set()
        assert enrollment.result(timeout=10).created
        role_change.result(timeout=10)
    reject(service, request_join, "ROLE_FORBIDDEN")
    assert len(snapshot(migrated_database)[1]) == 1


@pytest.mark.parametrize("retryable", [False, True])
def test_failure_after_insert_rolls_back_and_only_guaranteed_abort_is_retried(
    service, request_join, migrated_database, retryable,
):
    calls = []

    def fail_first_insert(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO enrollments"):
            calls.append(statement)
            if len(calls) == 1:
                if retryable:
                    cursor.execute("DO $$ BEGIN RAISE EXCEPTION USING ERRCODE = '40001'; END $$")
                else:
                    raise RuntimeError("Injected failure after enrollment insert")

    before = snapshot(migrated_database)
    event.listen(migrated_database, "after_cursor_execute", fail_first_insert)
    try:
        if retryable:
            assert request_join.submit(service).created
            assert len(calls) == 2
        else:
            with pytest.raises(RuntimeError, match="Injected failure"):
                request_join.submit(service)
            assert len(calls) == 1
            assert snapshot(migrated_database) == before
    finally:
        event.remove(migrated_database, "after_cursor_execute", fail_first_insert)
    if not retryable:
        assert request_join.submit(service).created
    assert len(snapshot(migrated_database)[1]) == 1
