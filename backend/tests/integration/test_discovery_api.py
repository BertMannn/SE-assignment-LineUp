from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import Engine, delete, event, literal, select, update
from sqlalchemy.orm import Session

from app.authentication.tokens import AccessTokens
from app.config import load_settings
from app.data_access import activities
from app.data_access.models import Activity, Court, Enrollment, PaymentMethod, User, Venue


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
PATH = "/api/v1/activities"
START = datetime(2099, 1, 15, 11, tzinfo=UTC)
HOUR = timedelta(hours=1)
OPEN_UNTIL = START - HOUR
PAST = datetime(2020, 1, 15, tzinfo=UTC)


@dataclass(frozen=True)
class Seed:
    venues: tuple[UUID, UUID]
    courts: tuple[UUID, UUID]
    players: tuple[UUID, UUID, UUID]
    manager: UUID


@pytest.fixture
def seed(migrated_database: Engine) -> Seed:
    venues = uuid4(), uuid4()
    courts = uuid4(), uuid4()
    players = uuid4(), uuid4(), uuid4()
    manager = uuid4()
    with Session(migrated_database) as session, session.begin():
        session.add_all([
            Venue(id=venues[0], name="Harbor", location="Odense", contact_information="fixture venue contact"),
            Venue(id=venues[1], name="Meadow", location="Nyborg"),
        ])
        session.flush()
        session.add_all([
            Court(id=courts[0], venue_id=venues[0], label="Hall A", kind="court", participant_capacity=20),
            Court(id=courts[1], venue_id=venues[1], label="Field B", kind="field"),
            User(id=manager, role="venue_manager", authorized_venue_id=venues[0],
                 email="manager-discovery@example.test", password_hash="fixture"),
            *[User(id=player, role="player", email=f"{player}@example.test", password_hash="fixture")
              for player in players],
        ])
    return Seed(venues, courts, players, manager)


def bearer(player: UUID, *, expired: bool = False) -> dict[str, str]:
    settings = load_settings().jwt_settings()
    tokens = AccessTokens(settings, clock=lambda: PAST) if expired else AccessTokens(settings)
    return {"Authorization": f"Bearer {tokens.issue(player)}"}


def published(
    engine: Engine, court_id: UUID, *, state: str = "pending", deadline: datetime = OPEN_UNTIL,
    start: datetime = START, sport: str = "badminton", activity_id: UUID | None = None,
) -> UUID:
    activity_id = activity_id or uuid4()
    with Session(engine) as session, session.begin():
        session.add(Activity(
            id=activity_id, court_id=court_id, sport=sport, starts_at=start, ends_at=start + HOUR,
            enrollment_deadline_at=deadline, cancellation_deadline_at=start,
            minimum_participants=1, maximum_participants=2, price_minor=5250, confirmation_state=state,
        ))
    return activity_id


def enrollment(engine: Engine, activity_id: UUID, player: UUID, *, state: str = "holding_place") -> str:
    method_id = uuid4()
    reference = f"fixture-reference:{method_id}"
    with Session(engine) as session, session.begin():
        session.add(PaymentMethod(
            id=method_id, player_id=player, provider_reference=reference, registered_at=PAST,
        ))
        session.flush()
        session.add(Enrollment(
            id=uuid4(), activity_id=activity_id, player_id=player, payment_method_id=method_id,
            participation_state=state, accepted_at=PAST,
            ended_at=None if state == "holding_place" else PAST + HOUR,
        ))
    return reference


def snapshot(engine: Engine) -> list[list]:
    with engine.connect() as connection:
        tables = (Activity.__table__, Enrollment.__table__, PaymentMethod.__table__)
        return [connection.execute(select(table).order_by(table.c.id)).all() for table in tables]


def assert_error(response: httpx.Response, status: int, code: str, message: str, challenge: str | None = None) -> None:
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": message}}
    assert response.headers.get("WWW-Authenticate") == challenge


@pytest.mark.parametrize("detail", [False, True], ids=["list", "detail"])
async def test_discovery_uses_token_and_current_persisted_role(client, migrated_database, seed, detail) -> None:
    activity_id = published(migrated_database, seed.courts[0])
    path = f"{PATH}/{activity_id}" if detail else PATH
    player_token = bearer(seed.players[0])
    assert (await client.get(path, headers=player_token)).status_code == 200
    assert_error(await client.get(path), 401, "AUTH_REQUIRED", "Authentication is required.", "Bearer")
    for headers in ({"Authorization": "Bearer invalid"}, bearer(seed.players[0], expired=True)):
        assert_error(await client.get(path, headers=headers), 401, "INVALID_TOKEN",
                     "The access token is invalid.", 'Bearer error="invalid_token"')
    assert_error(await client.get(path, headers=bearer(seed.manager)), 403, "ROLE_FORBIDDEN",
                 "Your account role cannot access this operation.")

    with migrated_database.begin() as connection:
        connection.execute(update(User).where(User.id == seed.players[0]).values(
            role="venue_manager", authorized_venue_id=seed.venues[1],
        ))
    assert_error(await client.get(path, headers=player_token), 403, "ROLE_FORBIDDEN",
                 "Your account role cannot access this operation.")
    with migrated_database.begin() as connection:
        connection.execute(update(User).where(User.id == seed.players[0]).values(
            role="player", authorized_venue_id=None,
        ))
    assert (await client.get(path, headers=player_token)).status_code == 200
    with migrated_database.begin() as connection:
        connection.execute(delete(User).where(User.id == seed.players[0]))
    assert_error(await client.get(path, headers=player_token), 401, "INVALID_TOKEN",
                 "The access token is invalid.", 'Bearer error="invalid_token"')


async def test_list_empty_without_published_activities(client, seed) -> None:
    response = await client.get(PATH, headers=bearer(seed.players[0]))
    assert response.status_code == 200
    assert response.json() == {"data": []}


async def test_list_sorted_across_venues_and_filtered_by_sport_and_availability(client, migrated_database, seed) -> None:
    # Insert the tied start times in reverse UUID order and use separate courts.
    high = published(migrated_database, seed.courts[0], activity_id=UUID(int=2), sport="football")
    low = published(migrated_database, seed.courts[1], activity_id=UUID(int=1), state="confirmed")
    first = published(migrated_database, seed.courts[0], start=START - HOUR)
    full = published(migrated_database, seed.courts[0], start=START + HOUR)
    published(migrated_database, seed.courts[0], state="payment_processing", start=START + 2 * HOUR)
    published(migrated_database, seed.courts[0], deadline=PAST, start=START + 3 * HOUR)
    published(migrated_database, seed.courts[0], state="cancelled", start=START + 4 * HOUR)
    for player in seed.players[:2]:
        enrollment(migrated_database, full, player)
    reference = enrollment(migrated_database, low, seed.players[0])
    enrollment(migrated_database, low, seed.players[0], state="cancelled_by_player")
    enrollment(migrated_database, low, seed.players[1], state="removed_for_payment_failure")
    enrollment(migrated_database, low, seed.players[2], state="cancelled_by_activity")

    before = snapshot(migrated_database)
    headers = bearer(seed.players[0])
    response = await client.get(PATH, headers=headers)
    assert response.status_code == 200
    assert set(response.json()) == {"data"}
    rows = response.json()["data"]
    assert [row["id"] for row in rows] == list(map(str, (first, low, high)))
    assert [row["confirmation_status"] for row in rows] == ["pending", "confirmed", "pending"]
    assert {row["enrollment_availability"] for row in rows} == {"available"}
    assert (rows[1]["participant_count"], rows[1]["remaining_capacity"]) == (1, 1)
    assert rows[1]["venue"]["id"] == str(seed.venues[1])
    assert rows[0]["venue"]["id"] == str(seed.venues[0])
    assert rows[1]["court"]["id"] == str(seed.courts[1])
    assert rows[0]["court"]["id"] == str(seed.courts[0])
    assert reference not in response.text
    assert all(str(player) not in response.text for player in seed.players)

    filtered = await client.get(PATH, params={"sport": "badminton"}, headers=headers)
    assert filtered.status_code == 200
    assert filtered.json() == {"data": rows[:2]}
    for filters, expected in (
        ({"location": "dEn"}, [rows[0], rows[2]]),
        ({"date": "2099-01-15"}, rows),
        ({"sport": "badminton", "location": "ODENSE", "date": "2099-01-15"}, rows[:1]),
        ({"sport": "football", "location": "Nyborg", "date": "2099-01-15"}, []),
        ({"location": "Harbor"}, []),  # Match location, not the venue name.
        ({"location": "%"}, []),
        ({"location": "_"}, []),
    ):
        response = await client.get(PATH, params=filters, headers=headers)
        assert response.status_code == 200
        assert response.json() == {"data": expected}
    unmatched = await client.get(PATH, params={"sport": "table-tennis"}, headers=headers)
    assert unmatched.status_code == 200
    assert unmatched.json() == {"data": []}
    assert snapshot(migrated_database) == before


@pytest.mark.parametrize("sport", ["", "Badminton", " badminton", "badminton ", "badminton\n", "bad_minton",
                                  "bad--minton", "badminton-", "bádminton"])
async def test_list_rejects_malformed_and_empty_filters(client, seed, sport) -> None:
    response = await client.get(PATH, params={"sport": sport}, headers=bearer(seed.players[0]))
    assert_error(response, 422, "VALIDATION_ERROR", "Check the request input.")


@pytest.mark.parametrize("first", ["tennis", "", "Badminton"], ids=["valid", "empty", "malformed"])
async def test_list_rejects_repeated_sport_filters(client, seed, first) -> None:
    response = await client.get(
        PATH, params=[("sport", first), ("sport", "badminton")], headers=bearer(seed.players[0]),
    )
    assert_error(response, 422, "VALIDATION_ERROR", "Check the request input.")


@pytest.mark.parametrize("params", [
    {"location": ""}, {"location": "   "}, {"location": "\u0085\u00a0"}, {"location": "Odense\x00"},
    {"date": ""}, {"date": "2099-1-15"}, {"date": "20990115"}, {"date": "2099-W02-4"},
    {"date": "2099-02-29"}, {"date": "2100-04-31"}, {"date": "2099-01-15T00:00:00Z"},
    {"date": "2099-01-15\n"}, {"date": "0000-01-01"}, {"city": "Odense"},
    [("location", "Odense"), ("location", "Nyborg")],
    [("date", "2099-01-15"), ("date", "2099-01-16")],
])
async def test_list_rejects_malformed_location_and_date_filters(client, seed, params) -> None:
    response = await client.get(PATH, params=params, headers=bearer(seed.players[0]))
    assert_error(response, 422, "VALIDATION_ERROR", "Check the request input.")


async def test_location_preserves_literal_characters_and_spaces(client, migrated_database, seed) -> None:
    special = published(migrated_database, seed.courts[0])
    published(migrated_database, seed.courts[1])
    with migrated_database.begin() as connection:
        connection.execute(update(Venue).where(Venue.id == seed.venues[0]).values(location="Åby /_% Hall"))
        connection.execute(update(Venue).where(Venue.id == seed.venues[1]).values(location="Åby /XX Hall"))

    headers = bearer(seed.players[0])
    for location, expected in (
        ("åBY /_%", [str(special)]),
        ("/_% ", [str(special)]),
        (" Åby /_%", []),
        ("/_%  ", []),
    ):
        response = await client.get(PATH, params={"location": location}, headers=headers)
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["data"]] == expected


@pytest.mark.parametrize("day,utc_start,utc_end,inside", [
    ("2099-01-16", "2099-01-15T23:00:00Z", "2099-01-16T23:00:00Z", []),
    ("2099-03-29", "2099-03-28T23:00:00Z", "2099-03-29T22:00:00Z", ["2099-03-29T01:00:00Z"]),
    ("2099-10-25", "2099-10-24T22:00:00Z", "2099-10-25T23:00:00Z",
     ["2099-10-25T00:30:00Z", "2099-10-25T01:30:00Z"]),
], ids=["winter", "spring-gap", "autumn-fold"])
async def test_date_filter_uses_copenhagen_midnights(client, migrated_database, seed, day, utc_start, utc_end, inside):
    start, end = map(datetime.fromisoformat, (utc_start, utc_end))
    expected = []
    for instant, court, matches in [
        (start - timedelta(microseconds=1), seed.courts[0], False),
        (start, seed.courts[1], True),
        *((datetime.fromisoformat(value), seed.courts[1], True) for value in inside),
        (end - timedelta(microseconds=1), seed.courts[0], True),
        (end, seed.courts[1], False),
    ]:
        activity_id = published(migrated_database, court, start=instant)
        if matches:
            expected.append(str(activity_id))

    def non_utc_session(connection):
        connection.exec_driver_sql("SET LOCAL TIME ZONE 'America/New_York'")

    event.listen(migrated_database, "begin", non_utc_session)
    try:
        response = await client.get(PATH, params={"date": day}, headers=bearer(seed.players[0]))
    finally:
        event.remove(migrated_database, "begin", non_utc_session)
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["data"]] == expected


async def test_date_filter_accepts_calendar_range_endpoints(client, seed):
    for day in ("0001-01-01", "9999-12-31"):
        response = await client.get(PATH, params={"date": day}, headers=bearer(seed.players[0]))
        assert response.status_code == 200
        assert response.json() == {"data": []}


async def test_detail_and_list_use_exact_public_shape_and_utc(client, migrated_database, seed) -> None:
    activity_id = published(migrated_database, seed.courts[0])
    headers = bearer(seed.players[2])  # A payment method is not needed to inspect an activity.
    expected = {
        "id": str(activity_id), "sport": "badminton",
        "venue": {"id": str(seed.venues[0]), "name": "Harbor", "location": "Odense"},
        "court": {"id": str(seed.courts[0]), "label": "Hall A", "kind": "court"},
        "starts_at": "2099-01-15T11:00:00Z", "ends_at": "2099-01-15T12:00:00Z",
        "enrollment_deadline_at": "2099-01-15T10:00:00Z", "cancellation_deadline_at": "2099-01-15T11:00:00Z",
        "minimum_participants": 1, "maximum_participants": 2, "participant_count": 0,
        "remaining_capacity": 2, "price_minor": 5250, "currency": "DKK",
        "confirmation_status": "pending", "enrollment_availability": "available",
    }

    def non_utc_session(connection):
        connection.exec_driver_sql("SET LOCAL TIME ZONE 'America/New_York'")

    event.listen(migrated_database, "begin", non_utc_session)
    try:
        listed = await client.get(PATH, headers=headers)
        detail = await client.get(f"{PATH}/{activity_id}", headers=headers)
    finally:
        event.remove(migrated_database, "begin", non_utc_session)
    assert listed.status_code == detail.status_code == 200
    assert listed.json() == {"data": [expected]}
    assert detail.json() == {"data": expected}
    for key in ("minimum_participants", "maximum_participants", "participant_count", "remaining_capacity", "price_minor"):
        assert type(detail.json()["data"][key]) is int


@pytest.mark.parametrize("state,deadline,count,availability", [
    ("confirmed", OPEN_UNTIL, 2, "full"), ("pending", OPEN_UNTIL, 3, "full"),
    ("payment_processing", OPEN_UNTIL, 2, "payment_processing"),
    ("pending", PAST, 0, "closed"), ("payment_processing", PAST, 2, "closed"),
    ("cancelled", PAST, 2, "cancelled"),
])
async def test_detail_includes_each_unavailable_state_without_mutation(
    client, migrated_database, seed, state, deadline, count, availability,
) -> None:
    activity_id = published(migrated_database, seed.courts[0], state=state, deadline=deadline)
    for player in seed.players[:count]:
        enrollment(migrated_database, activity_id, player)
    before = snapshot(migrated_database)
    headers = bearer(seed.players[0])
    detail = await client.get(f"{PATH}/{activity_id}", headers=headers)
    assert detail.status_code == 200
    data = detail.json()["data"]
    assert (data["confirmation_status"], data["enrollment_availability"]) == (state, availability)
    assert (data["participant_count"], data["remaining_capacity"]) == (count, 2 - count)
    listed = await client.get(PATH, headers=headers)
    assert listed.status_code == 200
    assert listed.json() == {"data": []}
    assert snapshot(migrated_database) == before


async def test_cutoff_equality_wins_over_processing_and_full(client, migrated_database, seed, monkeypatch) -> None:
    activity_id = published(migrated_database, seed.courts[0], state="payment_processing")
    for player in seed.players[:2]:
        enrollment(migrated_database, activity_id, player)
    # Keep the PostgreSQL query and replace only its statement clock at the cutoff.
    monkeypatch.setattr(activities.func, "statement_timestamp", lambda **kw: literal(OPEN_UNTIL, **kw), raising=False)
    headers = bearer(seed.players[0])
    listed = await client.get(PATH, headers=headers)
    assert listed.status_code == 200
    assert listed.json() == {"data": []}
    detail = await client.get(f"{PATH}/{activity_id}", headers=headers)
    assert detail.status_code == 200
    data = detail.json()["data"]
    assert (data["confirmation_status"], data["enrollment_availability"], data["remaining_capacity"]) == (
        "payment_processing", "closed", 0,
    )


async def test_detail_validates_uuid_and_reports_missing_activity(client, seed) -> None:
    headers = bearer(seed.players[0])
    missing = await client.get(f"{PATH}/{uuid4()}", headers=headers)
    assert_error(missing, 404, "ACTIVITY_NOT_FOUND", "Activity not found.")
    for value in ("not-a-uuid", "AAAAAAAA-AAAA-4AAA-AAAA-AAAAAAAAAAAA", uuid4().hex):
        detail = await client.get(f"{PATH}/{value}", headers=headers)
        assert_error(detail, 422, "VALIDATION_ERROR", "Check the request input.")


async def test_stale_list_result_remains_directly_inspectable(client, migrated_database, seed) -> None:
    activity_id = published(migrated_database, seed.courts[0])
    headers = bearer(seed.players[0])
    response = await client.get(PATH, headers=headers)
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["data"]] == [str(activity_id)]
    for player in seed.players[:2]:
        enrollment(migrated_database, activity_id, player)

    detail = await client.get(f"{PATH}/{activity_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["enrollment_availability"] == "full"
    listed = await client.get(PATH, headers=headers)
    assert listed.status_code == 200
    assert listed.json() == {"data": []}


async def test_reads_have_one_activity_statement_for_any_number_of_rows(client, migrated_database, seed) -> None:
    ids = [published(migrated_database, seed.courts[0], start=START + hour * HOUR) for hour in range(5)]
    headers = bearer(seed.players[0])
    statements = []

    def record_statement(_connection, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(migrated_database, "before_cursor_execute", record_statement)
    try:
        for path in (PATH, f"{PATH}?sport=badminton&location=Odense&date=2099-01-15", f"{PATH}/{ids[0]}"):
            statements.clear()
            response = await client.get(path, headers=headers)
            assert response.status_code == 200
            auth_query, activity_query = statements
            assert "FROM users" in auth_query
            assert "FROM activities" in activity_query and "LEFT OUTER JOIN enrollments" in activity_query
            assert "statement_timestamp()" in activity_query
    finally:
        event.remove(migrated_database, "before_cursor_execute", record_statement)
    assert migrated_database.pool.checkedout() == 0


async def test_read_projects_the_same_snapshot_when_data_changes_before_response(client, migrated_database, seed) -> None:
    activity_id = published(migrated_database, seed.courts[0])
    headers = bearer(seed.players[0])
    writer_ran = False

    def write_after_read(_connection, _cursor, statement, _params, _context, _executemany):
        nonlocal writer_ran
        if writer_ran or "FROM activities" not in statement:
            return
        writer_ran = True
        with migrated_database.begin() as writer:
            writer.execute(update(Venue).where(Venue.id == seed.venues[0]).values(name="New name", location="Kerteminde"))
            writer.execute(update(Activity).where(Activity.id == activity_id).values(confirmation_state="cancelled"))
        enrollment(migrated_database, activity_id, seed.players[1])

    event.listen(migrated_database, "after_cursor_execute", write_after_read)
    try:
        response = await client.get(PATH, params={"location": "Odense", "date": "2099-01-15"}, headers=headers)
    finally:
        event.remove(migrated_database, "after_cursor_execute", write_after_read)
    assert writer_ran and response.status_code == 200
    previous, = response.json()["data"]
    assert (previous["venue"]["name"], previous["confirmation_status"], previous["participant_count"]) == (
        "Harbor", "pending", 0,
    )
    detail = await client.get(f"{PATH}/{activity_id}", headers=headers)
    assert detail.status_code == 200
    current = detail.json()["data"]
    assert (current["venue"]["name"], current["confirmation_status"], current["participant_count"]) == (
        "New name", "cancelled", 1,
    )
