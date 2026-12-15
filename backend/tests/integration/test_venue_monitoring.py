from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, insert, literal, update

from app.data_access import activities
from app.data_access.models import Court, Enrollment, User

from .test_discovery_api import HOUR, OPEN_UNTIL, PAST, START, bearer, enrollment, published, seed
from .test_enrollment_api import quiet_api, suspend_recovery


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
PATH = "/api/v1/me/venue/activities"


async def test_monitoring_uses_current_assignment_and_role(quiet_api, migrated_database, seed):
    manager = bearer(seed.manager)
    other_manager = uuid4()
    assert (await quiet_api.get(PATH, headers=manager)).json() == {"data": []}
    activity = published(migrated_database, seed.courts[1])
    with migrated_database.begin() as writer:
        writer.execute(insert(User).values(id=other_manager, role="venue_manager",
                                           authorized_venue_id=seed.venues[1], email="other@example.test",
                                           password_hash="fixture"))

    assert (await quiet_api.get(PATH, params={"venue_id": str(seed.venues[1])}, headers=manager)).json() == {"data": []}
    other = await quiet_api.get(PATH, headers=bearer(other_manager))
    assert other.status_code == 200 and [row["id"] for row in other.json()["data"]] == [str(activity)]
    unauthenticated = await quiet_api.get(PATH)
    assert unauthenticated.status_code == 401 and unauthenticated.headers["WWW-Authenticate"] == "Bearer"
    assert (await quiet_api.get(PATH, headers=bearer(seed.players[0]))).status_code == 403
    with migrated_database.begin() as writer:
        writer.execute(update(User).where(User.id == seed.manager).values(authorized_venue_id=seed.venues[1]))
    assert (await quiet_api.get(PATH, headers=manager)).json() == other.json()
    with migrated_database.begin() as writer:
        writer.execute(update(User).where(User.id == seed.manager).values(role="player", authorized_venue_id=None))
    denied = await quiet_api.get(PATH, headers=manager)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "ROLE_FORBIDDEN"
    with migrated_database.begin() as writer:
        writer.execute(delete(User).where(User.id == seed.manager))
    missing = await quiet_api.get(PATH, headers=manager)
    assert missing.status_code == 401 and missing.json()["error"]["code"] == "INVALID_TOKEN"


async def test_monitoring_orders_all_states_and_returns_only_public_activity_fields(quiet_api, migrated_database, seed):
    court = uuid4()
    with migrated_database.begin() as writer:
        writer.execute(insert(Court).values(id=court, venue_id=seed.venues[0], label="Annex", kind="court"))
    pending = published(migrated_database, seed.courts[0], activity_id=UUID(int=2))
    confirmed = published(migrated_database, court, activity_id=UUID(int=1), state="confirmed")
    processing = published(migrated_database, court, start=START + HOUR, state="payment_processing")
    full = published(migrated_database, court, start=START + 2 * HOUR, state="confirmed")
    closed = published(migrated_database, court, start=PAST + HOUR, deadline=PAST, state="confirmed")
    cancelled = published(migrated_database, court, start=PAST + 2 * HOUR, deadline=PAST, state="cancelled")
    published(migrated_database, seed.courts[1])
    reference = enrollment(migrated_database, full, seed.players[0])
    enrollment(migrated_database, full, seed.players[1])
    enrollment(migrated_database, full, seed.players[2], state="removed_for_payment_failure")
    enrollment(migrated_database, pending, seed.players[0], state="cancelled_by_player")
    enrollment(migrated_database, cancelled, seed.players[2], state="cancelled_by_activity")

    response = await quiet_api.get(PATH, headers=bearer(seed.manager))
    assert response.status_code == 200
    rows = response.json()["data"]
    expected = [
        (closed, "confirmed", "closed", 0), (cancelled, "cancelled", "cancelled", 0),
        (confirmed, "confirmed", "available", 0), (pending, "pending", "available", 0),
        (processing, "payment_processing", "payment_processing", 0), (full, "confirmed", "full", 2),
    ]
    assert [(row["id"], row["confirmation_status"], row["enrollment_availability"], row["participant_count"])
            for row in rows] == [(str(key), status, availability, count) for key, status, availability, count in expected]
    for row in rows:
        detail = await quiet_api.get(f"/api/v1/activities/{row['id']}", headers=bearer(seed.players[0]))
        assert row == detail.json()["data"]
        assert row["remaining_capacity"] == row["maximum_participants"] - row["participant_count"]
    assert reference not in response.text and str(seed.players[0]) not in response.text


async def test_monitoring_cutoff_at_equality_takes_precedence_over_processing_and_full(
    quiet_api, migrated_database, seed, monkeypatch,
):
    activity = published(migrated_database, seed.courts[0], state="payment_processing")
    enrollment(migrated_database, activity, seed.players[0])
    enrollment(migrated_database, activity, seed.players[1])
    monkeypatch.setattr(activities.func, "statement_timestamp", lambda **kw: literal(OPEN_UNTIL, **kw), raising=False)

    monitored = await quiet_api.get(PATH, headers=bearer(seed.manager))
    detail = await quiet_api.get(f"/api/v1/activities/{activity}", headers=bearer(seed.players[0]))
    assert monitored.status_code == detail.status_code == 200
    data = detail.json()["data"]
    assert monitored.json() == {"data": [data]}
    assert (data["confirmation_status"], data["enrollment_availability"], data["remaining_capacity"]) == (
        "payment_processing", "closed", 0,
    )


async def test_monitoring_reads_authority_and_held_count_in_one_snapshot(quiet_api, migrated_database, seed):
    first = published(migrated_database, seed.courts[0], state="confirmed")
    published(migrated_database, seed.courts[0], start=START + HOUR)
    other = published(migrated_database, seed.courts[1])
    enrollment(migrated_database, first, seed.players[0])
    enrollment(migrated_database, first, seed.players[1])
    queries = []

    def update_after_read(_connection, _cursor, statement, _params, _context, _executemany):
        if not statement.startswith("SELECT"):
            return
        queries.append(statement)
        if len(queries) != 1:
            return
        with migrated_database.begin() as writer:
            writer.execute(update(Enrollment).where(Enrollment.player_id == seed.players[0]).values(
                participation_state="cancelled_by_player", ended_at=START,
            ))
            writer.execute(update(User).where(User.id == seed.manager).values(authorized_venue_id=seed.venues[1]))

    headers = bearer(seed.manager)
    event.listen(migrated_database, "after_cursor_execute", update_after_read)
    try:
        response = await quiet_api.get(PATH, headers=headers)
    finally:
        event.remove(migrated_database, "after_cursor_execute", update_after_read)
    assert response.status_code == 200
    assert len(queries) == 1
    first_row, _ = response.json()["data"]
    assert (first_row["id"], first_row["participant_count"], first_row["enrollment_availability"]) == (
        str(first), 2, "full",
    )
    assert [row["id"] for row in (await quiet_api.get(PATH, headers=headers)).json()["data"]] == [str(other)]
    with migrated_database.begin() as writer:
        writer.execute(update(User).where(User.id == seed.manager).values(authorized_venue_id=seed.venues[0]))
    first_row, _ = (await quiet_api.get(PATH, headers=headers)).json()["data"]
    assert (first_row["participant_count"], first_row["enrollment_availability"]) == (1, "available")
