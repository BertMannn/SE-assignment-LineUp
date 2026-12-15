import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from threading import Barrier, Lock
from time import monotonic
from uuid import UUID, uuid1, uuid4

import pytest
from sqlalchemy import event, select, text, update

from app import main
from app.data_access.models import (
    Activity, ConfirmationRun, Enrollment, Payment, PaymentAdjustment, PaymentAttempt, PaymentMethod, User,
)
from app.enrollment import service as enrollment_service
from app.integrations.payment_provider import PaymentProviderUnavailable, SimulatedPaymentProvider

from .test_compensation_recovery import adjustment_rows, recovery_service
from .test_confirmation_outcomes import services
from .test_discovery_api import bearer
from .test_enrollment_admission import PAST, Join, actors, publish, request_join, snapshot, wait_for_blocked_request
from .test_sim_provider_ledger import ledger_rows


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
HISTORY = "/api/v1/me/enrollments"


def join_path(join):
    return f"/api/v1/activities/{join.activity}/enrollments/{join.identity}"


async def put(client, join):
    return await client.put(join_path(join), json={"payment_method_id": str(join.method)}, headers=bearer(join.player))


async def detail(client, join):
    result = await client.get(f"{HISTORY}/{join.identity}", headers=bearer(join.player))
    assert result.status_code == 200, result.text
    return result.json()["data"]


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body


@pytest.fixture
def suspend_recovery(monkeypatch):
    # Keep durable intents visible while exercising individual transitions.
    @asynccontextmanager
    async def hold_worker(recovery, sessions):
        yield

    monkeypatch.setattr(main, "schedule_recovery", hold_worker)


@pytest.fixture
async def quiet_api(suspend_recovery, client):
    return client


async def test_accept_location_threshold_and_current_redelivery(quiet_api, request_join, actors, migrated_database):
    client = quiet_api
    location = f"{HISTORY}/{request_join.identity}"
    accepted = await put(client, request_join)
    assert accepted.status_code == 201, accepted.text
    assert accepted.headers["Location"] == location
    original = accepted.json()["data"]
    assert set(original) == {
        "id", "activity", "payment_method_id", "accepted_at", "ended_at", "participation_status",
        "cancellation_allowed", "payment",
    }
    assert original["id"] == str(request_join.identity)
    assert original["payment_method_id"] == str(request_join.method)
    assert original["accepted_at"].endswith("Z") and original["ended_at"] is None
    assert original["participation_status"] == "holding_place"
    assert original["cancellation_allowed"]
    assert original["payment"] == {"status": "pending", "adjustment": None}
    activity = await client.get(f"/api/v1/activities/{request_join.activity}", headers=bearer(request_join.player))
    assert activity.json()["data"] == original["activity"]
    assert snapshot(migrated_database)[3:] == ([], [], [])

    copy = await put(client, request_join)
    assert copy.status_code == 200 and copy.json() == accepted.json()
    assert "Location" not in copy.headers
    for player, method in zip(actors.players[1:], actors.methods[1:]):
        assert (await put(client, Join(player, request_join.activity, uuid4(), method))).status_code == 201
    replay = await put(client, request_join)
    current = await detail(client, request_join)
    assert replay.status_code == 200 and replay.json()["data"] == current
    assert current["payment"] == {"status": "processing", "adjustment": None}
    assert current["activity"]["confirmation_status"] == "payment_processing"
    assert not current["cancellation_allowed"]
    _, enrollments, _, runs, payments, attempts = snapshot(migrated_database)
    assert len(enrollments) == len(payments) == len(attempts) == 3
    run, = runs
    assert {payment.confirmation_run_id for payment in payments} == {run.id}
    assert ledger_rows(migrated_database) == []


@pytest.mark.parametrize("case", ["player", "activity", "method"])
async def test_identity_conflicts_return_same_generic_error(quiet_api, request_join, actors, migrated_database, case):
    assert (await put(quiet_api, request_join)).status_code == 201
    before = snapshot(migrated_database)
    changes = {
        "player": {"player": actors.players[1], "method": actors.methods[1]},
        "activity": {"activity": uuid4()},
        "method": {"method": actors.alternate_method},
    }
    response = await put(quiet_api, replace(request_join, **changes[case]))
    assert assert_error(response, 409, "ENROLLMENT_ID_CONFLICT") == {
        "error": {"code": "ENROLLMENT_ID_CONFLICT", "message": "That enrollment ID is already in use."},
    }
    assert snapshot(migrated_database) == before


@pytest.mark.parametrize(("code", "status"), [
    ("ACTIVITY_NOT_FOUND", 404), ("PAYMENT_METHOD_NOT_FOUND", 404), ("ALREADY_ENROLLED", 409),
    ("ACTIVITY_FULL", 409), ("ENROLLMENT_CLOSED", 409), ("ACTIVITY_PAYMENT_PROCESSING", 409),
    ("ACTIVITY_CANCELLED", 409),
])
async def test_rejected_new_public_join_leaves_no_work(
    quiet_api, request_join, actors, migrated_database, postgres_sessions, code, status,
):
    join = request_join
    if code == "ACTIVITY_NOT_FOUND":
        join = replace(join, activity=uuid4())
    elif code == "PAYMENT_METHOD_NOT_FOUND":
        join = replace(join, method=actors.methods[1])
    elif code in {"ALREADY_ENROLLED", "ACTIVITY_FULL"}:
        assert (await put(quiet_api, join)).status_code == 201
        if code == "ALREADY_ENROLLED":
            join = replace(join, identity=uuid4())
        else:
            with postgres_sessions.begin() as session:
                row = session.get_one(Activity, join.activity)
                row.minimum_participants = row.maximum_participants = 1
                row.confirmation_state = "confirmed"
            replay = await put(quiet_api, join)
            assert replay.status_code == 200
            assert replay.json()["data"]["activity"]["enrollment_availability"] == "full"
            join = Join(actors.players[1], join.activity, uuid4(), actors.methods[1])
    else:
        with postgres_sessions.begin() as session:
            row = session.get_one(Activity, join.activity)
            if code == "ENROLLMENT_CLOSED":
                row.enrollment_deadline_at = PAST
            else:
                row.confirmation_state = {
                    "ACTIVITY_PAYMENT_PROCESSING": "payment_processing", "ACTIVITY_CANCELLED": "cancelled",
                }[code]
    before = snapshot(migrated_database)
    assert_error(await put(quiet_api, join), status, code)
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == []


@pytest.mark.parametrize("case", ["anonymous", "expired", "missing_account", "manager", "changed_role"])
async def test_public_enrollment_operations_require_current_player(quiet_api, request_join, actors, postgres_sessions, case):
    client = quiet_api
    assert (await put(client, request_join)).status_code == 201
    settings = {
        "anonymous": ({}, 401, "AUTH_REQUIRED"),
        "expired": (bearer(request_join.player, expired=True), 401, "INVALID_TOKEN"),
        "missing_account": (bearer(uuid4()), 401, "INVALID_TOKEN"),
        "manager": (bearer(actors.manager), 403, "ROLE_FORBIDDEN"),
        "changed_role": (bearer(request_join.player), 403, "ROLE_FORBIDDEN"),
    }
    headers, status, code = settings[case]
    if case == "changed_role":
        with postgres_sessions.begin() as session:
            account = session.get_one(User, request_join.player)
            account.role = "venue_manager"
            account.authorized_venue_id = actors.venue

    replay = await client.put(join_path(request_join), json={"payment_method_id": str(request_join.method)}, headers=headers)
    for response in (replay, await client.get(HISTORY, headers=headers),
                     await client.get(f"{HISTORY}/{request_join.identity}", headers=headers)):
        assert_error(response, status, code)
        if status == 401:
            assert response.headers["WWW-Authenticate"].startswith("Bearer")


async def test_join_returns_committed_result_when_role_changes_after_admission(
    quiet_api, request_join, actors, postgres_sessions, monkeypatch,
):
    with postgres_sessions.begin() as session:
        session.get_one(Activity, request_join.activity).confirmation_state = "confirmed"
    admission = main.app.state.enrollment_admission
    join = admission.join

    def change_role_after_admission(*args, **kwargs):
        result = join(*args, **kwargs)
        with postgres_sessions.begin() as session:
            account = session.get_one(User, request_join.player)
            account.role = "venue_manager"
            account.authorized_venue_id = actors.venue
        return result

    monkeypatch.setattr(admission, "join", change_role_after_admission)
    accepted = await put(quiet_api, request_join)
    assert accepted.status_code == 201, accepted.text
    assert accepted.headers["Location"] == f"{HISTORY}/{request_join.identity}"
    assert accepted.json()["data"]["payment"] == {"status": "processing", "adjustment": None}
    assert_late_workflow(postgres_sessions, request_join, "ready")
    assert_error(await put(quiet_api, request_join), 403, "ROLE_FORBIDDEN")
    assert_error(
        await quiet_api.get(f"{HISTORY}/{request_join.identity}", headers=bearer(request_join.player)),
        403, "ROLE_FORBIDDEN",
    )


@pytest.mark.parametrize("case", [
    "activity_uuid", "enrollment_uuid", "non_v4", "method_uuid", "uppercase_method",
    "missing_method", "wrong_type", "array", "extra", "malformed_json",
])
async def test_join_validation_rejects_noncanonical_or_invalid_input(
    quiet_api, request_join, migrated_database, case,
):
    client = quiet_api
    path = join_path(request_join)
    body = {"payment_method_id": str(request_join.method)}
    if case == "activity_uuid":
        path = path.replace(str(request_join.activity), request_join.activity.hex)
    elif case == "enrollment_uuid":
        path = path.replace(str(request_join.identity), request_join.identity.urn)
    elif case == "non_v4":
        path = join_path(replace(request_join, identity=uuid1()))
    headers = bearer(request_join.player)
    payloads = {
        "method_uuid": {"payment_method_id": "unrecognized"},
        "uppercase_method": {"payment_method_id": "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"},
        "missing_method": {}, "wrong_type": {"payment_method_id": 1}, "array": [body],
        "extra": body | {"private_fixture": True},
    }
    kwargs = {"content": "{", "headers": headers | {"Content-Type": "application/json"}} if case == "malformed_json" else {
        "json": payloads.get(case, body), "headers": headers,
    }
    response = await client.put(path, **kwargs)
    expected = (400, "MALFORMED_JSON") if case == "malformed_json" else (422, "VALIDATION_ERROR")
    assert_error(response, *expected)
    assert "private_fixture" not in response.text and "unrecognized" not in response.text
    assert snapshot(migrated_database)[1] == []
    assert snapshot(migrated_database)[3:] == ([], [], [])


async def test_owned_history_tie_breaks_by_uuid_and_keeps_terminal_enrollments(
    quiet_api, request_join, actors, migrated_database, postgres_sessions,
):
    client = quiet_api
    newest = replace(request_join, identity=UUID(int=0x20000000000040008000000000000000))
    tied = replace(request_join, identity=UUID(int=0x10000000000040008000000000000000))
    oldest = replace(request_join, activity=publish(migrated_database, actors.courts[1]), identity=uuid4())
    other = Join(actors.players[1], request_join.activity, uuid4(), actors.methods[1])
    for join in (newest, oldest, other):
        assert (await put(client, join)).status_code == 201
    with postgres_sessions.begin() as session:
        enrollment = session.get_one(Enrollment, newest.identity)
        enrollment.participation_state = "cancelled_by_player"
        enrollment.ended_at = enrollment.accepted_at
        session.get_one(Enrollment, oldest.identity).accepted_at = PAST
    assert (await put(client, tied)).status_code == 201
    with postgres_sessions.begin() as session:
        session.get_one(Enrollment, tied.identity).accepted_at = session.get_one(Enrollment, newest.identity).accepted_at
        session.get_one(Activity, newest.activity).enrollment_deadline_at = PAST
    replay = await put(client, newest)
    assert replay.status_code == 200
    terminal = replay.json()["data"]
    assert terminal["activity"]["enrollment_availability"] == "closed"
    assert terminal["participation_status"] == "cancelled_by_player"
    assert terminal["ended_at"] == terminal["accepted_at"]
    assert not terminal["cancellation_allowed"]
    assert not (await detail(client, tied))["cancellation_allowed"]

    headers = bearer(request_join.player)
    history = await client.get(HISTORY, headers=headers)
    assert history.status_code == 200
    assert [row["id"] for row in history.json()["data"]] == [str(join.identity) for join in (tied, newest, oldest)]
    assert history.json()["data"][1] == terminal
    inaccessible = await client.get(f"{HISTORY}/{other.identity}", headers=headers)
    absent = await client.get(f"{HISTORY}/{uuid4()}", headers=headers)
    assert assert_error(inaccessible, 404, "ENROLLMENT_NOT_FOUND") == assert_error(absent, 404, "ENROLLMENT_NOT_FOUND")
    assert_error(await client.get(f"{HISTORY}/{tied.identity.hex}", headers=headers), 422, "VALIDATION_ERROR")
    assert (await client.get(HISTORY, headers=bearer(actors.unregistered_player))).json() == {"data": []}
    with postgres_sessions.begin() as session:
        session.get_one(Activity, newest.activity).confirmation_state = "cancelled"
    replay = await put(client, newest)
    assert replay.status_code == 200 and replay.json()["data"]["activity"]["enrollment_availability"] == "cancelled"


async def wait_for_status(client, join, expected):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        status = await detail(client, join)
        if status["payment"]["status"] == expected:
            return status
        await asyncio.sleep(0.02)
    pytest.fail(f"Expected public payment status {expected}")


def assert_late_workflow(sessions, join, *states):
    with sessions() as session:
        payment = session.scalars(select(Payment).where(Payment.enrollment_id == join.identity)).one()
        attempts = session.scalars(select(PaymentAttempt).where(PaymentAttempt.payment_id == payment.id)
                                   .order_by(PaymentAttempt.attempt_no)).all()
        assert payment.confirmation_run_id is None and payment.amount_minor == 5250
        assert [attempt.state for attempt in attempts] == list(states)
        assert [attempt.attempt_no for attempt in attempts] == list(range(1, len(states) + 1))
        assert session.get_one(Activity, join.activity).confirmation_state == "confirmed"
        return [f"charge:{attempt.id}" for attempt in attempts]


@pytest.mark.parametrize(("outcomes", "public_status", "participation"), [
    (("succeeded",), "successful", "holding_place"),
    (("declined", "succeeded"), "successful", "holding_place"),
    (("declined", "declined"), "failed", "removed_for_payment_failure"),
])
async def test_late_join_commit_wakes_recovery_and_collects_under_independent_workflow(
    client, request_join, migrated_database, postgres_sessions, monkeypatch, outcomes, public_status, participation,
):
    join = request_join
    with postgres_sessions.begin() as session:
        session.get_one(Activity, join.activity).confirmation_state = "confirmed"
    submitted = []
    submit = SimulatedPaymentProvider.submit_charge

    def inspect_submission(provider, request):
        with postgres_sessions.begin() as session:
            session.execute(select(Activity.id).where(Activity.id == join.activity)
                            .with_for_update(key_share=True, nowait=True))
            stored = session.get_one(PaymentAttempt, UUID(request.operation_key.split(":")[1]))
            assert stored.state == "in_flight"
            assert session.get_one(Enrollment, join.identity).payment_method_id == join.method
        submitted.append(request)
        adapter = SimulatedPaymentProvider(postgres_sessions, decide_charge=lambda _: outcomes[len(submitted) - 1])
        return submit(adapter, request)

    monkeypatch.setattr(SimulatedPaymentProvider, "submit_charge", inspect_submission)
    accepted = await put(client, join)
    assert accepted.status_code == 201, accepted.text
    result = await wait_for_status(client, join, public_status)
    assert result["participation_status"] == participation
    assert result["activity"]["confirmation_status"] == "confirmed"
    assert result["activity"]["participant_count"] == (0 if public_status == "failed" else 1)
    assert (result["ended_at"] is not None) == (public_status == "failed")
    keys = assert_late_workflow(postgres_sessions, join, *outcomes)
    assert [request.operation_key for request in submitted] == keys
    assert {request.method_reference for request in submitted} == {f"fixture-{join.method}"}
    assert {request.amount_minor for request in submitted} == {5250}
    assert {(row.operation_key, row.outcome) for row in ledger_rows(migrated_database)} == set(zip(keys, outcomes))
    with postgres_sessions.begin() as session:
        assert session.scalars(select(ConfirmationRun)).all() == []
        session.get_one(Activity, join.activity).enrollment_deadline_at = PAST
    replay = await put(client, join)
    assert replay.status_code == 200
    assert replay.json()["data"]["payment"] == result["payment"]
    assert replay.json()["data"]["activity"]["enrollment_availability"] == "closed"
    assert replay.json()["data"]["cancellation_allowed"] == (public_status == "successful")


async def blocked_deliveries(client, engine, joins):
    pids = set()
    guard = Lock()

    def observe_lock(connection, cursor, statement, params, context, many):
        if "FOR NO KEY UPDATE" in statement:
            with guard:
                pids.add(cursor.connection.info.backend_pid)

    def detach(connection):
        # Give each contender an independently checked-out PostgreSQL connection.
        connection.detach()

    with engine.begin() as blocker:
        blocker.execute(select(Activity.id).where(Activity.id == joins[0].activity)
                        .with_for_update(key_share=True))
        event.listen(engine, "engine_connect", detach)
        event.listen(engine, "before_cursor_execute", observe_lock)
        waiting = 0
        try:
            tasks = [asyncio.create_task(put(client, join)) for join in joins]
            deadline = monotonic() + 10
            while monotonic() < deadline:
                with guard:
                    contenders = list(pids)
                if len(contenders) == len(joins):
                    blocker.execute(text("SELECT pg_stat_clear_snapshot()"))
                    waiting = blocker.execute(text("""
                        SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(:pids) AND wait_event_type = 'Lock'
                    """), {"pids": contenders}).scalar_one()
                    if waiting == len(joins):
                        break
                await asyncio.sleep(0.01)
        finally:
            event.remove(engine, "before_cursor_execute", observe_lock)
            event.remove(engine, "engine_connect", detach)
    replies = await asyncio.gather(*tasks)
    assert waiting == len(joins), f"Expected {len(joins)} concurrent PostgreSQL lock waiters"
    return replies


async def test_twenty_public_requests_compete_for_the_last_confirmed_place(
    client, actors, migrated_database, postgres_sessions,
):
    activity = publish(migrated_database, actors.courts[0], minimum=1, maximum=2)
    incumbent = Join(actors.players[0], activity, uuid4(), actors.methods[0])
    assert (await put(client, incumbent)).status_code == 201
    before = await wait_for_status(client, incumbent, "successful")
    assert before["activity"]["confirmation_status"] == "confirmed"
    assert before["activity"]["remaining_capacity"] == 1
    ledger_before, = ledger_rows(migrated_database)
    challengers = [Join(uuid4(), activity, uuid4(), uuid4()) for _ in range(20)]
    with postgres_sessions.begin() as session:
        session.add_all(User(id=join.player, email=f"{join.player}@example.test", role="player", password_hash="fixture")
                        for join in challengers)
        session.flush()
        session.add_all(PaymentMethod(id=join.method, player_id=join.player, registered_at=PAST,
                                      provider_reference=f"fixture-{join.method}") for join in challengers)

    responses = await blocked_deliveries(client, migrated_database, challengers)
    winners = [join for join, result in zip(challengers, responses) if result.status_code == 201]
    assert len(winners) == 1, [result.text for result in responses]
    winner, = winners
    for result in responses:
        if result.status_code != 201:
            assert_error(result, 409, "ACTIVITY_FULL")
    result = await wait_for_status(client, winner, "successful")
    assert result["activity"]["participant_count"] == 2 and result["activity"]["remaining_capacity"] == 0
    winner_key, = assert_late_workflow(postgres_sessions, winner, "succeeded")
    _, enrollments, _, runs, payments, attempts = snapshot(migrated_database)
    assert {row.id for row in enrollments} == {incumbent.identity, winner.identity}
    assert all(row.participation_state == "holding_place" for row in enrollments)
    assert {row.enrollment_id for row in payments} == {incumbent.identity, winner.identity}
    assert len(runs) == 1 and len(attempts) == 2
    ledger = ledger_rows(migrated_database)
    assert len(ledger) == 2 and ledger_before in ledger
    assert {(row.operation_key, row.kind, row.outcome) for row in ledger} == {
        (ledger_before.operation_key, "charge", "succeeded"), (winner_key, "charge", "succeeded"),
    }


async def test_concurrent_matching_delivery_has_one_public_acceptance_and_charge(
    client, request_join, migrated_database, postgres_sessions,
):
    with postgres_sessions.begin() as session:
        session.get_one(Activity, request_join.activity).confirmation_state = "confirmed"
    replies = await blocked_deliveries(client, migrated_database, [request_join, request_join])
    assert sorted(reply.status_code for reply in replies) == [200, 201]
    assert {reply.json()["data"]["id"] for reply in replies} == {str(request_join.identity)}
    assert all(("Location" in reply.headers) == (reply.status_code == 201) for reply in replies)
    await wait_for_status(client, request_join, "successful")
    key, = assert_late_workflow(postgres_sessions, request_join, "succeeded")
    ledger, = ledger_rows(migrated_database)
    assert ledger.operation_key == key and ledger.outcome == "succeeded"


async def test_cross_activity_identity_race_rolls_back_losing_payment(
    quiet_api, request_join, actors, migrated_database, postgres_sessions,
):
    other = replace(request_join, activity=publish(migrated_database, actors.courts[1], state="confirmed"))
    with postgres_sessions.begin() as session:
        session.get_one(Activity, request_join.activity).confirmation_state = "confirmed"
    gate = Barrier(2, timeout=8)

    def synchronize(connection, cursor, statement, params, context, many):
        if statement.startswith("INSERT INTO enrollments"):
            gate.wait()

    event.listen(migrated_database, "before_cursor_execute", synchronize)
    try:
        replies = await asyncio.gather(put(quiet_api, request_join), put(quiet_api, other))
    finally:
        event.remove(migrated_database, "before_cursor_execute", synchronize)
    assert sorted(reply.status_code for reply in replies) == [201, 409]
    losing = next(reply for reply in replies if reply.status_code == 409)
    assert_error(losing, 409, "ENROLLMENT_ID_CONFLICT")
    winner = next(join for join, reply in zip((request_join, other), replies) if reply.status_code == 201)
    assert_late_workflow(postgres_sessions, winner, "ready")
    _, enrollments, _, runs, payments, attempts = snapshot(migrated_database)
    assert len(enrollments) == len(payments) == len(attempts) == 1
    assert enrollments[0].activity_id == winner.activity and not runs
    assert ledger_rows(migrated_database) == []


@pytest.mark.parametrize("after_provider_commit", [False, True])
async def test_recover_unknown_late_charge_with_same_key_after_enrollment_cutoff(
    quiet_api, request_join, migrated_database, postgres_sessions, after_provider_commit,
):
    join = request_join
    with postgres_sessions.begin() as session:
        session.get_one(Activity, join.activity).confirmation_state = "confirmed"
    assert (await put(quiet_api, join)).status_code == 201
    key, = assert_late_workflow(postgres_sessions, join, "ready")
    requests = []

    class Interrupted(SimulatedPaymentProvider):
        def submit_charge(self, request):
            requests.append(request)
            if after_provider_commit:
                super().submit_charge(request)
            raise PaymentProviderUnavailable

    recovery_service(postgres_sessions, Interrupted(postgres_sessions)).run_pass()
    assert assert_late_workflow(postgres_sessions, join, "in_flight") == [key]
    assert [request.operation_key for request in requests] == [key]
    assert len(ledger_rows(migrated_database)) == int(after_provider_commit)
    in_flight = await detail(quiet_api, join)
    assert in_flight["cancellation_allowed"]
    assert in_flight["payment"] == {"status": "processing", "adjustment": None}
    notifications = "/api/v1/me/notifications"
    headers = bearer(join.player)
    assert (await quiet_api.get(notifications, headers=headers)).json() == {"data": []}

    with postgres_sessions.begin() as session:
        activity = session.get_one(Activity, join.activity)
        activity.enrollment_deadline_at = PAST
        activity.price_minor = 9_000
    recovery_service(postgres_sessions).run_pass()
    assert assert_late_workflow(postgres_sessions, join, "succeeded") == [key]
    charge, = ledger_rows(migrated_database)
    assert (charge.operation_key, charge.amount_minor, charge.method_reference, charge.outcome) == (
        key, 5250, f"fixture-{join.method}", "succeeded",
    )
    replay = await put(quiet_api, join)
    assert replay.status_code == 200 and replay.json()["data"]["payment"]["status"] == "successful"
    assert replay.json()["data"]["activity"]["enrollment_availability"] == "closed"
    assert (await quiet_api.get(notifications, headers=headers)).json() == {"data": []}


async def test_ready_late_join_and_its_additional_attempt_collect_after_cutoff(
    quiet_api, request_join, migrated_database, postgres_sessions,
):
    with postgres_sessions.begin() as session:
        session.get_one(Activity, request_join.activity).confirmation_state = "confirmed"
    assert (await put(quiet_api, request_join)).status_code == 201
    key, = assert_late_workflow(postgres_sessions, request_join, "ready")
    with postgres_sessions.begin() as session:
        session.get_one(Activity, request_join.activity).enrollment_deadline_at = PAST
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: "declined" if request.operation_key == key else "succeeded",
    )
    recovery_service(postgres_sessions, provider).run_pass()
    original, additional = assert_late_workflow(postgres_sessions, request_join, "declined", "succeeded")
    assert original == key
    assert {(row.operation_key, row.outcome) for row in ledger_rows(migrated_database)} == {
        (original, "declined"), (additional, "succeeded"),
    }
    data = await detail(quiet_api, request_join)
    assert data["payment"]["status"] == "successful"
    assert data["cancellation_allowed"] and data["activity"]["enrollment_availability"] == "closed"


@pytest.mark.parametrize("stage", ["enrollments", "payments", "payment_attempts"])
async def test_late_join_rolls_back_after_each_preparation_write(
    client, request_join, migrated_database, postgres_sessions, stage,
):
    with postgres_sessions.begin() as session:
        session.get_one(Activity, request_join.activity).confirmation_state = "confirmed"
    before = snapshot(migrated_database)
    writes = []

    def fail_after_write(connection, cursor, statement, params, context, many):
        if statement.startswith(f"INSERT INTO {stage} "):
            writes.append(stage)
            raise RuntimeError("Injected admission failure")

    event.listen(migrated_database, "after_cursor_execute", fail_after_write)
    try:
        assert_error(await put(client, request_join), 500, "INTERNAL_ERROR")
    finally:
        event.remove(migrated_database, "after_cursor_execute", fail_after_write)
    assert writes == [stage]
    assert snapshot(migrated_database) == before
    assert ledger_rows(migrated_database) == []
    assert (await put(client, request_join)).status_code == 201
    await wait_for_status(client, request_join, "successful")
    assert len(ledger_rows(migrated_database)) == 1


async def test_late_join_terminal_outcome_rollback_replays_without_a_third_attempt(
    quiet_api, request_join, migrated_database, postgres_sessions,
):
    join = request_join
    with postgres_sessions.begin() as session:
        session.get_one(Activity, join.activity).confirmation_state = "confirmed"
    assert (await put(quiet_api, join)).status_code == 201
    key, = assert_late_workflow(postgres_sessions, join, "ready")
    provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=lambda request: "declined")
    workflow, _ = services(postgres_sessions, provider)
    failures = []

    def fail_after_release(connection, cursor, statement, params, context, many):
        if statement.startswith("UPDATE enrollments"):
            failures.append(statement)
            raise RuntimeError("Injected participation release failure")

    event.listen(migrated_database, "after_cursor_execute", fail_after_release)
    try:
        with pytest.raises(RuntimeError, match="Injected participation release failure"):
            workflow.collect(join.activity, UUID(key.split(":")[1]))
    finally:
        event.remove(migrated_database, "after_cursor_execute", fail_after_release)
    assert len(failures) == 1
    keys = assert_late_workflow(postgres_sessions, join, "declined", "in_flight")
    assert {row.operation_key for row in ledger_rows(migrated_database)} == set(keys)
    assert (await detail(quiet_api, join))["participation_status"] == "holding_place"
    notifications = "/api/v1/me/notifications"
    headers = bearer(join.player)
    assert (await quiet_api.get(notifications, headers=headers)).json() == {"data": []}
    recovery_service(postgres_sessions).run_pass()
    result = await detail(quiet_api, join)
    assert result["participation_status"] == "removed_for_payment_failure"
    assert result["payment"]["status"] == "failed"
    assert result["activity"]["participant_count"] == 0
    assert assert_late_workflow(postgres_sessions, join, "declined", "declined") == keys
    assert len(ledger_rows(migrated_database)) == 2
    first, = (await quiet_api.get(notifications, headers=headers)).json()["data"]
    assert first["type"] == "payment_failed"
    assert first["activity_id"] == str(join.activity)

    rejoin = replace(join, identity=uuid4())
    assert (await put(quiet_api, rejoin)).status_code == 201
    new_key, = assert_late_workflow(postgres_sessions, rejoin, "ready")
    workflow.collect(join.activity, UUID(new_key.split(":")[1]))
    second, previous = (await quiet_api.get(notifications, headers=headers)).json()["data"]
    assert previous == first
    assert second["id"] != first["id"]
    assert (second["type"], second["activity_id"]) == ("payment_failed", first["activity_id"])


@pytest.mark.parametrize("stage", ["equality", "lock_wait"])
async def test_confirmed_public_join_checks_exact_cutoff_after_waiting(
    quiet_api, request_join, migrated_database, postgres_sessions, monkeypatch, stage,
):
    join = request_join
    with postgres_sessions.begin() as session:
        row = session.get_one(Activity, join.activity)
        row.confirmation_state = "confirmed"
        if stage == "lock_wait":
            row.enrollment_deadline_at = session.scalar(text("SELECT clock_timestamp() + interval '2 seconds'"))
        cutoff = row.enrollment_deadline_at
    if stage == "equality":
        monkeypatch.setattr(enrollment_service, "database_clock", lambda _: cutoff)
        response = await put(quiet_api, join)
    else:
        with migrated_database.begin() as blocker:
            blocker.execute(select(Activity.id).where(Activity.id == join.activity).with_for_update(key_share=True))
            pid = blocker.scalar(text("SELECT pg_backend_pid()"))
            pending = asyncio.create_task(put(quiet_api, join))
            # Run the existing server-side blocking probe without blocking ASGI routing.
            with migrated_database.connect() as observer:
                await asyncio.to_thread(wait_for_blocked_request, observer, pid)
            assert blocker.scalar(text("SELECT clock_timestamp() < :cutoff"), {"cutoff": cutoff})
            blocker.execute(text("SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (:cutoff - clock_timestamp()))))"),
                            {"cutoff": cutoff})
        response = await pending
    assert_error(response, 409, "ENROLLMENT_CLOSED")
    assert snapshot(migrated_database)[1] == []
    assert snapshot(migrated_database)[3:] == ([], [], [])


async def test_history_projects_latest_workflow_and_only_public_adjustment_fields(
    quiet_api, actors, migrated_database, postgres_sessions,
):
    activity = publish(migrated_database, actors.courts[0], minimum=2)
    survivor, failed = [
        Join(player, activity, uuid4(), method) for player, method in zip(actors.players[:2], actors.methods[:2])
    ]
    for join in (survivor, failed):
        assert (await put(quiet_api, join)).status_code == 201
    with postgres_sessions() as session:
        attempts = dict(session.execute(select(Payment.enrollment_id, PaymentAttempt.id)
                                        .join(PaymentAttempt, PaymentAttempt.payment_id == Payment.id)).all())
    provider = SimulatedPaymentProvider(
        postgres_sessions, decide_charge=lambda request: (
            "declined" if request.method_reference == f"fixture-{failed.method}" else "succeeded"
        ),
    )
    workflow, _ = services(postgres_sessions, provider)
    workflow.collect(activity, attempts[survivor.identity])
    workflow.collect(activity, attempts[failed.identity])
    adjustment, = adjustment_rows(postgres_sessions)
    requested = await detail(quiet_api, survivor)
    assert requested["payment"] == {"status": "processing", "adjustment": {"kind": "reversal", "status": "requested"}}
    assert requested["activity"]["confirmation_status"] == "payment_processing" and not requested["cancellation_allowed"]
    failed_data = await detail(quiet_api, failed)
    assert failed_data["payment"] == {"status": "failed", "adjustment": None}
    assert failed_data["participation_status"] == "removed_for_payment_failure"
    with postgres_sessions.begin() as session:
        stored = session.get_one(PaymentAdjustment, adjustment.id)
        stored.state = "needs_attention"
        stored.last_error_code = "provider_rejected"
    parked = await quiet_api.get(f"{HISTORY}/{survivor.identity}", headers=bearer(survivor.player))
    assert parked.json()["data"]["payment"] == {
        "status": "processing", "adjustment": {"kind": "reversal", "status": "needs_attention"},
    }
    assert all(private not in parked.text for private in (
        "provider_rejected", "provider_reference", "operation_key", "charge:", "fixture-",
    ))
    with postgres_sessions.begin() as session:
        stored = session.get_one(PaymentAdjustment, adjustment.id)
        stored.state = "resolving"
        stored.last_error_code = None
    resolving = await detail(quiet_api, survivor)
    assert resolving["payment"] == {"status": "processing", "adjustment": {"kind": "reversal", "status": "resolving"}}
    recovery_service(postgres_sessions).run_pass()
    reversed_data = await detail(quiet_api, survivor)
    assert reversed_data["payment"] == {"status": "reversed", "adjustment": {"kind": "reversal", "status": "succeeded"}}
    assert reversed_data["activity"]["confirmation_status"] == "pending" and reversed_data["cancellation_allowed"]
    reversal, = [row for row in ledger_rows(migrated_database) if row.kind == "reversal"]
    assert reversal.target_charge_key == f"charge:{attempts[survivor.identity]}"

    failed_replay = await put(quiet_api, failed)
    assert failed_replay.status_code == 200 and failed_replay.json()["data"]["payment"]["status"] == "failed"
    fresh = replace(failed, identity=uuid4())
    assert (await put(quiet_api, fresh)).status_code == 201
    history = await quiet_api.get(HISTORY, headers=bearer(survivor.player))
    current, = history.json()["data"]
    assert current["payment"] == {"status": "processing", "adjustment": None}
    assert current["participation_status"] == "holding_place"
    with postgres_sessions() as session:
        assert session.get_one(PaymentAdjustment, adjustment.id).state == "succeeded"
        assert session.scalars(select(Payment.sequence_no).where(Payment.enrollment_id == survivor.identity)
                               .order_by(Payment.sequence_no)).all() == [1, 2]
    recovery_service(postgres_sessions).run_pass()
    assert (await detail(quiet_api, survivor))["payment"] == {"status": "successful", "adjustment": None}


@pytest.mark.parametrize("kind", ["refund", "reversal"])
async def test_history_status_uses_one_statement_for_multiple_enrollments(
    quiet_api, request_join, actors, migrated_database, postgres_sessions, kind,
):
    join = request_join
    second = replace(join, activity=publish(migrated_database, actors.courts[1]), identity=uuid4())
    with postgres_sessions.begin() as session:
        session.get_one(Activity, join.activity).confirmation_state = "confirmed"
    for item in (join, second):
        assert (await put(quiet_api, item)).status_code == 201
    recovery_service(postgres_sessions).run_pass()
    with postgres_sessions.begin() as session:
        row = session.get_one(Enrollment, join.identity)
        row.participation_state = "cancelled_by_player" if kind == "refund" else "cancelled_by_activity"
        row.ended_at = row.accepted_at
        charge = session.scalars(select(PaymentAttempt).join(Payment)).one()
        session.add(PaymentAdjustment(
            id=uuid4(), charge_attempt_id=charge.id, kind=kind, state="succeeded",
            requested_at=charge.resolved_at, completed_at=charge.resolved_at, provider_reference="internal-adjustment",
        ))

    statements = []

    def observe(connection, cursor, statement, params, context, many):
        statements.append(statement)

    event.listen(migrated_database, "before_cursor_execute", observe)
    try:
        response = await quiet_api.get(HISTORY, headers=bearer(join.player))
    finally:
        event.remove(migrated_database, "before_cursor_execute", observe)
    assert response.status_code == 200, response.text
    status_queries = [statement for statement in statements if "enrollments" in statement]
    assert len(status_queries) == 1
    views = {view["id"]: view for view in response.json()["data"]}
    assert views[str(join.identity)]["payment"] == {
        "status": "refunded" if kind == "refund" else "reversed", "adjustment": {"kind": kind, "status": "succeeded"},
    }
    assert views[str(join.identity)]["activity"]["participant_count"] == 0
    assert views[str(second.identity)]["activity"]["participant_count"] == 1
    assert "internal-adjustment" not in response.text
