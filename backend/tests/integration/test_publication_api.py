from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import anyio
import httpx
import pytest
from sqlalchemy import Connection, Engine, event, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.activity.schedule import parse_copenhagen_wall_time
from app.api import activity as activity_api
from app.authentication.tokens import AccessTokens
from app.config import load_settings
from app.data_access.models import Activity, Court, User, Venue
from app.enrollment import service as enrollment
from app.modules import publication


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
PATH = "/api/v1/activities"
FIELDS = {
    "sport": "doubles-tennis", "starts_at": "2099-01-15T12:00:00+01:00",
    "ends_at": "2099-01-15T13:00:00+01:00",
    "enrollment_deadline_at": "2099-01-15T12:00:00+01:00",
    "cancellation_deadline_at": "2099-01-14T12:00:00+01:00",
    "minimum_participants": 4, "maximum_participants": 8, "price_minor": 5000,
}
START = parse_copenhagen_wall_time(FIELDS["starts_at"])
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Facilities:
    venue: UUID
    other_venue: UUID
    court: UUID
    other_court: UUID
    manager: UUID
    other_manager: UUID
    player: UUID

    def body(self, **overrides: Any) -> dict:
        return {"court_id": str(self.court), **FIELDS, **overrides}


@pytest.fixture
def facilities(migrated_database: Engine) -> Facilities:
    ids = Facilities(*(uuid4() for _ in range(7)))
    with Session(migrated_database) as session, session.begin():
        session.add_all([
            Venue(id=ids.venue, name="Harbor", location="Odense", supported_sports=["badminton"]),
            Venue(id=ids.other_venue, name="Meadow", location="Odense"),
        ])
        session.flush()
        session.add_all([
            Court(id=ids.court, venue_id=ids.venue, kind="court", label="Hall A",
                  sport_type="badminton", participant_capacity=2),
            Court(id=ids.other_court, venue_id=ids.other_venue, kind="field", label="Field B"),
            User(id=ids.manager, role="venue_manager", authorized_venue_id=ids.venue,
                 email="harbor@example.test", password_hash="test-fixture-hash"),
            User(id=ids.other_manager, role="venue_manager", authorized_venue_id=ids.other_venue,
                 email="meadow@example.test", password_hash="test-fixture-hash"),
            User(id=ids.player, role="player", email="player@example.test", password_hash="test-fixture-hash"),
        ])
    return ids


def bearer(account_id: UUID) -> dict[str, str]:
    tokens = AccessTokens(load_settings().jwt_settings())
    return {"Authorization": f"Bearer {tokens.issue(account_id)}"}


async def publish(client: httpx.AsyncClient, facilities: Facilities, **overrides) -> httpx.Response:
    return await client.post(PATH, headers=bearer(facilities.manager), json=facilities.body(**overrides))


def rows(engine: Engine) -> dict[UUID, str]:
    with Session(engine) as session:
        return dict(session.execute(select(Activity.id, Activity.confirmation_state)).tuples().all())


def seed_activity(
    engine: Engine, court_id: UUID, state: str, deadline: datetime,
    *, start: datetime = START, end: datetime = START + HOUR, activity_id: UUID | None = None,
) -> UUID:
    activity_id = activity_id or uuid4()
    with Session(engine) as session, session.begin():
        session.add(Activity(
            id=activity_id, court_id=court_id, sport="tennis", starts_at=start, ends_at=end,
            enrollment_deadline_at=deadline, cancellation_deadline_at=start,
            minimum_participants=2, maximum_participants=4, price_minor=0, confirmation_state=state,
        ))
    return activity_id


async def test_publication_response_and_committed_activity(client, facilities, migrated_database) -> None:
    headers = bearer(facilities.manager)
    monitoring = "/api/v1/me/venue/activities"
    assert (await client.get(monitoring, headers=headers)).json() == {"data": []}
    response = await publish(client, facilities)
    assert response.status_code == 201
    activity_id = UUID(response.json()["data"]["id"])
    assert response.json() == {"data": {
        "id": str(activity_id), "sport": "doubles-tennis",
        "venue": {"id": str(facilities.venue), "name": "Harbor", "location": "Odense"},
        "court": {"id": str(facilities.court), "label": "Hall A", "kind": "court"},
        "starts_at": "2099-01-15T11:00:00Z", "ends_at": "2099-01-15T12:00:00Z",
        "enrollment_deadline_at": "2099-01-15T11:00:00Z",
        "cancellation_deadline_at": "2099-01-14T11:00:00Z",
        "minimum_participants": 4, "maximum_participants": 8,
        "participant_count": 0, "remaining_capacity": 8, "price_minor": 5000,
        "currency": "DKK", "confirmation_status": "pending", "enrollment_availability": "available",
    }}
    assert (await client.get(monitoring, headers=headers)).json() == {"data": [response.json()["data"]]}
    with Session(migrated_database) as session:
        activity = session.get_one(Activity, activity_id)
        assert activity.court_id == facilities.court
        assert activity.confirmation_state == "pending"
        assert activity.sport == FIELDS["sport"]
        assert (activity.minimum_participants, activity.maximum_participants, activity.price_minor) == (4, 8, 5000)
        for field in ("starts_at", "ends_at", "enrollment_deadline_at", "cancellation_deadline_at"):
            assert getattr(activity, field) == parse_copenhagen_wall_time(FIELDS[field])


async def test_publication_from_both_autumn_folds_allows_elapsed_time_and_closed_creation(
    client, facilities, migrated_database,
) -> None:
    response = await publish(
        client, facilities, starts_at="2026-10-25T02:30:00+02:00", ends_at="2026-10-25T02:30:00+01:00",
        cancellation_deadline_at="2026-10-25T02:30:00+02:00",
        enrollment_deadline_at="2026-10-25T02:15:00+02:00",
        minimum_participants=2**31 - 1, maximum_participants=2**31 - 1, price_minor=2**53 - 1,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["starts_at"] == "2026-10-25T00:30:00Z"
    assert data["ends_at"] == "2026-10-25T01:30:00Z"
    assert (data["confirmation_status"], data["enrollment_availability"]) == ("pending", "closed")
    assert (data["remaining_capacity"], data["price_minor"]) == (2**31 - 1, 2**53 - 1)
    assert rows(migrated_database) == {UUID(data["id"]): "pending"}


@pytest.mark.parametrize("field", ["court_id", *FIELDS])
async def test_all_request_fields_required(client, facilities, migrated_database, field) -> None:
    body = facilities.body()
    del body[field]
    response = await client.post(PATH, headers=bearer(facilities.manager), json=body)
    assert response.status_code == 422
    assert set(response.json()["error"]["fields"]) == {field}
    assert not rows(migrated_database)


@pytest.mark.parametrize("field", [
    "id", "venue_id", "confirmation_state", "confirmation_status", "participant_count",
    "remaining_capacity", "enrollment_availability", "currency", "manager_id", "account_id", "unexpected",
])
async def test_overposting_is_rejected_without_reflecting_unknown_fields(client, facilities, field) -> None:
    response = await publish(client, facilities, **{field: "untrusted input"})
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "VALIDATION_ERROR", "message": "Check the request input."}}


@pytest.mark.parametrize("field,value", [
    ("court_id", "invalid"), ("court_id", "00000000000000000000000000000000"),
    ("sport", "Badminton"), ("sport", "badminton\x00"),
    ("minimum_participants", True), ("minimum_participants", 4.0), ("minimum_participants", 0),
    ("minimum_participants", 2**31), ("maximum_participants", "8"), ("maximum_participants", 2**31),
    ("maximum_participants", 3), ("price_minor", False), ("price_minor", 2.5),
    ("price_minor", -1), ("price_minor", 2**53),
    ("ends_at", FIELDS["starts_at"]), ("ends_at", "2099-01-15T11:00:00+01:00"),
    ("enrollment_deadline_at", FIELDS["ends_at"]), ("cancellation_deadline_at", FIELDS["ends_at"]),
    ("starts_at", "2026-03-29T02:30:00+01:00"), ("starts_at", "2099-01-15T12:00:00+02:00"),
    ("starts_at", "2099-01-15T12:00:00"), ("starts_at", 4072167600),
    ("cancellation_deadline_at", "2099-01-14T12:00:00Z"),
])
async def test_invalid_values_are_sanitized(client, facilities, migrated_database, field, value) -> None:
    response = await publish(client, facilities, **{field: value})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert set(response.json()["error"]["fields"]) == {field}
    assert not rows(migrated_database)


async def test_malformed_json_is_sanitized(client, facilities) -> None:
    response = await client.post(PATH, headers=bearer(facilities.manager) | {"Content-Type": "application/json"},
                                 content=b'{"secret-looking-field":')
    assert response.status_code == 400
    assert response.json() == {"error": {"code": "MALFORMED_JSON", "message": "The request body is not valid JSON."}}


@pytest.mark.parametrize("invalid", [False, True])
async def test_bearer_challenges(client, facilities, invalid) -> None:
    headers = {"Authorization": "Bearer malformed"} if invalid else {}
    response = await client.post(PATH, json=facilities.body(), headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == ("INVALID_TOKEN" if invalid else "AUTH_REQUIRED")
    assert response.headers["WWW-Authenticate"] == ('Bearer error="invalid_token"' if invalid else "Bearer")


async def test_scope_and_current_account_from_an_existing_token(client, facilities, migrated_database) -> None:
    headers = bearer(facilities.manager)
    forbidden = await client.post(PATH, json=facilities.body(), headers=bearer(facilities.player))
    assert (forbidden.status_code, forbidden.json()["error"]["code"]) == (403, "ROLE_FORBIDDEN")
    failures = [await client.post(PATH, json=facilities.body(court_id=str(court)), headers=headers)
                for court in (facilities.other_court, uuid4())]
    failures.append(await client.post(PATH, json=facilities.body(), headers=bearer(facilities.other_manager)))
    assert all(r.status_code == 404 for r in failures)
    assert all(r.json() == {"error": {"code": "COURT_NOT_FOUND", "message": "Court not found."}} for r in failures)

    with Session(migrated_database) as session, session.begin():
        account = session.get_one(User, facilities.manager)
        account.authorized_venue_id = facilities.other_venue
    assert (await client.post(PATH, json=facilities.body(), headers=headers)).status_code == 404
    accepted = await client.post(PATH, json=facilities.body(court_id=str(facilities.other_court)), headers=headers)
    assert accepted.status_code == 201
    assert accepted.json()["data"]["venue"]["id"] == str(facilities.other_venue)

    with Session(migrated_database) as session, session.begin():
        user = session.get_one(User, facilities.manager)
        user.role, user.authorized_venue_id = "player", None
    forbidden = await client.post(PATH, json=facilities.body(), headers=headers)
    assert (forbidden.status_code, forbidden.json()["error"]["code"]) == (403, "ROLE_FORBIDDEN")
    with Session(migrated_database) as session, session.begin():
        session.delete(session.get_one(User, facilities.manager))
    deleted = await client.post(PATH, json=facilities.body(), headers=headers)
    assert (deleted.status_code, deleted.json()["error"]["code"]) == (401, "INVALID_TOKEN")


async def test_invalid_venue_assignment_retains_distinct_error(client, facilities, migrated_database) -> None:
    with migrated_database.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE users DROP CONSTRAINT ck_users_role_venue")
        connection.execute(update(User).where(User.id == facilities.manager).values(authorized_venue_id=None))
    response = await publish(client, facilities)
    assert (response.status_code, response.json()["error"]["code"]) == (403, "VENUE_ACCESS_DENIED")
    assert not rows(migrated_database)


@pytest.mark.parametrize("state", ["pending", "payment_processing", "confirmed"])
async def test_reserving_overlap_blocks_publication(client, facilities, migrated_database, state) -> None:
    deadline = START - timedelta(days=36500) if state == "confirmed" else START
    existing = seed_activity(migrated_database, facilities.court, state, deadline)
    response = await publish(client, facilities)
    assert response.status_code == 409
    assert response.json() == {"error": {"code": "COURT_TIME_CONFLICT",
                                         "message": "This court already has an activity in that time slot."}}
    assert rows(migrated_database) == {existing: state}


@pytest.mark.parametrize("state", ["pending", "payment_processing", "cancelled"])
async def test_expired_or_cancelled_reservation_releases_slot(client, facilities, migrated_database, state) -> None:
    existing = seed_activity(migrated_database, facilities.court, state, START - timedelta(days=36500))
    response = await publish(client, facilities, price_minor=0)
    assert response.status_code == 201
    assert rows(migrated_database) == {existing: "cancelled", UUID(response.json()["data"]["id"]): "pending"}


async def test_multiple_candidates_expire_at_equality_and_unrelated_activities_remain(
    client, facilities, migrated_database, monkeypatch,
) -> None:
    with migrated_database.connect() as connection:
        cutoff = connection.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    monkeypatch.setattr(enrollment, "database_clock", lambda session: cutoff)
    first = seed_activity(migrated_database, facilities.court, "pending", cutoff, end=START + HOUR / 2)
    second = seed_activity(migrated_database, facilities.court, "payment_processing", cutoff,
                           start=START + HOUR / 2)
    adjacent = seed_activity(migrated_database, facilities.court, "pending", cutoff,
                             start=START + HOUR, end=START + 2 * HOUR)
    other = seed_activity(migrated_database, facilities.other_court, "payment_processing", cutoff)
    response = await publish(client, facilities)
    assert response.status_code == 201
    assert rows(migrated_database) == {first: "cancelled", second: "cancelled", adjacent: "pending",
                                      other: "payment_processing", UUID(response.json()["data"]["id"]): "pending"}


async def test_conflict_rolls_back_expiry_with_the_insert(client, facilities, migrated_database) -> None:
    expired = seed_activity(migrated_database, facilities.court, "pending", START - timedelta(days=36500),
                            end=START + HOUR / 2)
    active = seed_activity(migrated_database, facilities.court, "pending", START, start=START + HOUR / 2)
    assert (await publish(client, facilities)).status_code == 409
    assert rows(migrated_database) == {expired: "pending", active: "pending"}


async def test_unrelated_exclusion_is_sanitized_as_an_internal_error(client, facilities, migrated_database, caplog) -> None:
    seed_activity(migrated_database, facilities.court, "confirmed", START)
    with migrated_database.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE activities RENAME CONSTRAINT ex_activities_court_schedule TO unrelated_test_exclusion")
    response = await publish(client, facilities)
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred."}}
    assert "unrelated_test_exclusion" not in caplog.text


async def test_activity_openapi(client) -> None:
    schema = (await client.get("/openapi.json")).json()
    operation = schema["paths"][PATH]["post"]
    assert operation["security"] == [{"HTTPBearer": []}]
    assert set(operation["responses"]) == {"201", "400", "401", "403", "404", "409", "422", "500", "503"}
    request = schema["components"]["schemas"]["PublicationRequest"]
    assert set(request["required"]) == {"court_id", *FIELDS}
    assert request["additionalProperties"] is False
    assert request["properties"]["court_id"]["format"] == "uuid"
    assert request["properties"]["starts_at"]["format"] == "date-time"
    assert request["properties"]["sport"]["pattern"] == "^[a-z0-9]+(?:-[a-z0-9]+)*$"
    for field in ("minimum_participants", "maximum_participants", "price_minor"):
        value = request["properties"][field]
        expected = (0, 2**53 - 1) if field == "price_minor" else (1, 2**31 - 1)
        assert value["type"] == "integer"
        assert (value["minimum"], value["maximum"]) == expected
    assert operation["responses"]["201"]["content"]["application/json"]["schema"]["$ref"].endswith("Success_ActivityResponse_")
    assert "WWW-Authenticate" in operation["responses"]["401"]["headers"]


async def wait_for_blocked_request(observer: Connection, blocker_pid: int, count: int = 1) -> None:
    with anyio.fail_after(10):
        while True:
            observer.exec_driver_sql("SELECT pg_stat_clear_snapshot()")
            waiting = observer.exec_driver_sql(
                """
                WITH RECURSIVE blocked(pid) AS (
                    VALUES (%s::integer)
                    UNION
                    SELECT activity.pid FROM pg_stat_activity AS activity
                    JOIN blocked ON blocked.pid = ANY(pg_blocking_pids(activity.pid))
                    WHERE activity.datname = current_database()
                )
                SELECT count(*) - 1 FROM blocked
                """, (blocker_pid,),
            ).scalar_one()
            if waiting >= count:
                return
            await anyio.sleep(0.01)


@pytest.mark.parametrize("relation", ["overlap", "adjacent", "different_courts"])
async def test_concurrent_publications_respect_court_scope(client, facilities, migrated_database, relation) -> None:
    responses: dict[str, httpx.Response] = {}
    first_body = facilities.body()
    second_body = facilities.body()
    if relation == "adjacent":
        second_body |= {"starts_at": FIELDS["ends_at"], "ends_at": "2099-01-15T14:00:00+01:00"}
    if relation == "different_courts":
        second_court = uuid4()
        with Session(migrated_database) as session, session.begin():
            session.add(Court(id=second_court, venue_id=facilities.venue, kind="court", label="Hall B"))
        second_body["court_id"] = str(second_court)

    async def request(key: str, account_id: UUID, body: dict, done: anyio.Event) -> None:
        responses[key] = await client.post(PATH, headers=bearer(account_id), json=body)
        done.set()

    first_done, second_done = anyio.Event(), anyio.Event()
    with anyio.fail_after(15):
        async with anyio.create_task_group() as tasks:
            with migrated_database.begin() as holder:
                holder.execute(select(Court.id).where(Court.id == facilities.court).with_for_update())
                pid = holder.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                tasks.start_soon(request, "first", facilities.manager, first_body, first_done)
                await wait_for_blocked_request(holder, pid)
                tasks.start_soon(request, "second", facilities.manager, second_body, second_done)
                if relation == "different_courts":
                    await second_done.wait()
                    assert not first_done.is_set()
                    assert responses["second"].status_code == 201
                else:
                    await wait_for_blocked_request(holder, pid, count=2)
    statuses = sorted(response.status_code for response in responses.values())
    assert statuses == ([201, 409] if relation == "overlap" else [201, 201])
    assert set(rows(migrated_database)) == {
        UUID(response.json()["data"]["id"]) for response in responses.values() if response.status_code == 201
    }


async def test_authority_is_rechecked_after_waiting_for_the_court(client, facilities, migrated_database) -> None:
    responses = []

    async def request() -> None:
        responses.append(await publish(client, facilities))

    async with anyio.create_task_group() as tasks:
        with migrated_database.begin() as holder:
            holder.execute(select(Court.id).where(Court.id == facilities.court).with_for_update())
            pid = holder.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            tasks.start_soon(request)
            await wait_for_blocked_request(holder, pid)
            with migrated_database.begin() as change:
                change.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
                change.execute(update(User).where(User.id == facilities.manager)
                               .values(authorized_venue_id=facilities.other_venue))
    assert responses[0].status_code == 404
    assert not rows(migrated_database)


@pytest.mark.parametrize("caller,status,code", [
    ("player", 403, "ROLE_FORBIDDEN"), ("other_manager", 404, "COURT_NOT_FOUND"),
])
async def test_unauthorized_requests_do_not_wait_for_court_or_expire_reservations(
    client, facilities, migrated_database, caller, status, code,
) -> None:
    expired = seed_activity(migrated_database, facilities.court, "pending", START - timedelta(days=36500))
    with migrated_database.begin() as holder:
        holder.execute(select(Court.id).where(Court.id == facilities.court).with_for_update())
        responses = []
        done = anyio.Event()

        async def request() -> None:
            responses.append(await client.post(PATH, headers=bearer(getattr(facilities, caller)), json=facilities.body()))
            done.set()

        # Release the database lock before joining a timed-out request's worker.
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(request)
            try:
                with anyio.fail_after(10):
                    await done.wait()
            finally:
                holder.rollback()
    response, = responses
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert rows(migrated_database) == {expired: "pending"}


async def test_activity_locks_use_uuid_order_and_authority_is_protected_until_commit(
    client, facilities, migrated_database,
) -> None:
    low, high = sorted([uuid4(), uuid4()])
    seed_activity(migrated_database, facilities.court, "pending", START - timedelta(days=36500),
                  end=START + HOUR / 2, activity_id=high)
    seed_activity(migrated_database, facilities.court, "payment_processing", START,
                  start=START + HOUR / 2, activity_id=low)
    responses = []

    async def request() -> None:
        responses.append(await publish(client, facilities))

    async with anyio.create_task_group() as tasks:
        with migrated_database.begin() as holder:
            holder.execute(select(Activity.id).where(Activity.id == low).with_for_update())
            pid = holder.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            tasks.start_soon(request)
            await wait_for_blocked_request(holder, pid)
            with migrated_database.begin() as probe:
                # The higher UUID is still unlocked while the publication waits on the lower one.
                assert probe.scalar(select(Activity.id).where(Activity.id == high)
                                    .with_for_update(key_share=True, nowait=True)) == high
                # Both the lock used by a non-key update and the stronger deletion lock conflict.
                for non_key_update in (True, False):
                    with pytest.raises(OperationalError) as error, probe.begin_nested():
                        probe.execute(select(User.id).where(User.id == facilities.manager)
                                      .with_for_update(key_share=non_key_update, nowait=True))
                    assert error.value.orig.sqlstate == "55P03"
            # Move the deadline to the current database instant immediately before releasing the row.
            holder.exec_driver_sql("UPDATE activities SET enrollment_deadline_at = clock_timestamp() WHERE id = %s",
                                   (low,))
    response, = responses
    assert response.status_code == 201
    assert rows(migrated_database) == {low: "cancelled", high: "cancelled", UUID(response.json()["data"]["id"]): "pending"}


@pytest.mark.parametrize("condition,failures,status,attempts", [
    ("serialization_failure", 1, 201, 2),
    ("deadlock_detected", 1, 201, 2),
    ("serialization_failure", 3, 503, 3),
])
async def test_aborted_transaction_retried_in_a_fresh_session(
    client, facilities, migrated_database, monkeypatch, condition, failures, status, attempts,
) -> None:
    seen = []
    original_read = publication.read_activity_availability

    def read_availability(session: Session, activity_ids):
        seen.append(session)
        if len(seen) <= failures:
            session.connection().exec_driver_sql(
                f"DO $$ BEGIN RAISE {condition} USING MESSAGE = 'synthetic diagnostic'; END $$"
            )
        return original_read(session, activity_ids)

    monkeypatch.setattr(publication, "read_activity_availability", read_availability)
    response = await publish(client, facilities)
    assert response.status_code == status
    assert len(set(seen)) == attempts
    assert migrated_database.pool.checkedout() == 0
    if status == 201:
        assert rows(migrated_database) == {UUID(response.json()["data"]["id"]): "pending"}
    else:
        assert response.json()["error"]["code"] == "TEMPORARILY_UNAVAILABLE"
        assert "synthetic diagnostic" not in response.text
        assert not rows(migrated_database)


async def test_uncertain_commit_is_not_replayed(client, facilities, migrated_database, caplog) -> None:
    expired = seed_activity(migrated_database, facilities.court, "pending", START - timedelta(days=36500))
    commits = []

    def fail_commit(connection: Connection) -> None:
        commits.append(connection)
        raise OperationalError(None, None, RuntimeError("synthetic commit diagnostic"), connection_invalidated=True)

    event.listen(migrated_database, "commit", fail_commit)
    try:
        response = await publish(client, facilities)
    finally:
        event.remove(migrated_database, "commit", fail_commit)
    assert len(commits) == 1
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "TEMPORARILY_UNAVAILABLE"
    assert "synthetic commit diagnostic" not in response.text + caplog.text
    assert rows(migrated_database) == {expired: "pending"}


async def test_retry_reevaluates_authority_after_rolling_back_expiry(
    client, facilities, migrated_database, monkeypatch,
) -> None:
    expired = seed_activity(migrated_database, facilities.court, "pending", START - timedelta(days=36500))

    def abort(session: Session, _activity_ids) -> None:
        session.connection().exec_driver_sql("DO $$ BEGIN RAISE serialization_failure; END $$")

    def reassign(_delay: float) -> None:
        assert rows(migrated_database) == {expired: "pending"}
        with migrated_database.begin() as connection:
            connection.execute(update(User).where(User.id == facilities.manager)
                               .values(authorized_venue_id=facilities.other_venue))

    monkeypatch.setattr(publication, "read_activity_availability", abort)
    monkeypatch.setattr(publication, "sleep", reassign)
    response = await publish(client, facilities)
    assert (response.status_code, response.json()["error"]["code"]) == (404, "COURT_NOT_FOUND")
    assert rows(migrated_database) == {expired: "pending"}


async def test_response_construction_failure_does_not_repeat_committed_publication(
    client, facilities, migrated_database, monkeypatch,
) -> None:
    def fail_response(**_fields: object) -> None:
        raise RuntimeError("synthetic response diagnostic")

    # Patch construction only. Keep the route's captured generic response model intact.
    class ResponseFactory:
        def __class_getitem__(cls, _model: object):
            return fail_response

    monkeypatch.setattr(activity_api, "Success", ResponseFactory)
    response = await publish(client, facilities)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "synthetic response diagnostic" not in response.text
    assert list(rows(migrated_database).values()) == ["pending"]
