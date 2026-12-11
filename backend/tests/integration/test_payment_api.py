import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import delete, inspect, select, update
from sqlalchemy.orm import Session

from app import main
from app.authentication.tokens import AccessTokens
from app.config import load_settings
from app.data_access.models import PaymentMethod, User, Venue
from app.integrations import payment_provider


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
PATH = "/api/v1/me/payment-methods"
PAST = datetime(2020, 1, 15, tzinfo=UTC)
CARD_SENTINEL = "4111111111111111"
PRIVATE_REFERENCE = "private-fixture-provider-reference"


@pytest.fixture
def actors(migrated_database):
    first, second, manager, venue = (uuid4() for _ in range(4))
    with Session(migrated_database) as session, session.begin():
        session.add(Venue(id=venue, name="Harbor", location="Odense"))
        session.flush()
        session.add_all([
            User(id=account_id, email=f"{account_id}@example.test", role=role,
                 password_hash="fixture", authorized_venue_id=assignment)
            for account_id, role, assignment in [
                (first, "player", None), (second, "player", None), (manager, "venue_manager", venue),
            ]
        ])
    return first, second, manager, venue


def bearer(account_id, *, expired=False):
    settings = load_settings().jwt_settings()
    tokens = AccessTokens(settings, clock=lambda: PAST) if expired else AccessTokens(settings)
    return {"Authorization": f"Bearer {tokens.issue(account_id)}"}


def assert_error(response, status, code, message, challenge=None):
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": message}}
    assert response.headers.get("WWW-Authenticate") == challenge


def methods(engine):
    with Session(engine) as session:
        return session.scalars(select(PaymentMethod).order_by(PaymentMethod.registered_at, PaymentMethod.id)).all()


async def test_register_persists_only_opaque_reference_and_returns_exact_public_contract(client, migrated_database, actors):
    player, other, _, _ = actors
    headers = bearer(player)
    empty = await client.get(PATH, headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {"data": []}

    created = await client.post(PATH, headers=headers, json={})
    assert created.status_code == 201
    row, = methods(migrated_database)
    assert row.player_id == player
    assert row.id.version == 4
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", row.provider_reference)
    assert row.provider_reference not in created.text
    assert {column["name"] for column in inspect(migrated_database).get_columns("payment_methods")} == {
        "id", "player_id", "provider_reference", "registered_at",
    }

    timestamp = created.json()["data"]["registered_at"]
    assert timestamp.endswith("Z")
    assert datetime.fromisoformat(timestamp) == row.registered_at
    expected = {"id": str(row.id), "kind": "simulated", "registered_at": timestamp}
    assert created.json() == {"data": expected}
    assert (await client.get(PATH, headers=headers)).json() == {"data": [expected]}
    assert (await client.get(PATH, headers=bearer(other))).json() == {"data": []}


async def test_lists_only_current_players_methods_by_time_then_uuid(client, migrated_database, actors):
    player, other, _, _ = actors
    with Session(migrated_database) as session, session.begin():
        for identity, owner, registered_at in [
            (2, player, PAST), (1, player, PAST), (3, player, PAST - timedelta(days=1)),
            (4, other, PAST),
        ]:
            session.add(PaymentMethod(id=UUID(int=identity), player_id=owner, registered_at=registered_at,
                                      provider_reference=f"private-fixture-reference-{identity}"))
    for owner, expected_order in [(player, [3, 1, 2]), (other, [4])]:
        response = await client.get(PATH, headers=bearer(owner))
        assert response.status_code == 200
        assert response.json() == {"data": [
            {"id": str(UUID(int=identity)), "kind": "simulated",
             "registered_at": "2020-01-14T00:00:00Z" if identity == 3 else "2020-01-15T00:00:00Z"}
            for identity in expected_order
        ]}


@pytest.mark.parametrize("verb", ["GET", "POST"])
async def test_payment_methods_require_live_authentication_and_current_player_role(
    client, migrated_database, actors, verb, monkeypatch,
):
    player, _, manager, venue = actors
    token = bearer(player)
    body = {"json": {}} if verb == "POST" else {}
    calls = []

    def issue_reference(size):
        calls.append(size)
        return PRIVATE_REFERENCE

    monkeypatch.setattr(payment_provider, "token_urlsafe", issue_reference)
    assert_error(await client.request(verb, PATH, **body), 401, "AUTH_REQUIRED",
                 "Authentication is required.", "Bearer")
    for headers in ({"Authorization": "Bearer invalid"}, bearer(player, expired=True)):
        assert_error(await client.request(verb, PATH, headers=headers, **body), 401, "INVALID_TOKEN",
                     "The access token is invalid.", 'Bearer error="invalid_token"')
    assert_error(await client.request(verb, PATH, headers=bearer(manager), **body), 403, "ROLE_FORBIDDEN",
                 "Your account role cannot access this operation.")
    with migrated_database.begin() as connection:
        connection.execute(update(User).where(User.id == player).values(role="venue_manager", authorized_venue_id=venue))
    assert_error(await client.request(verb, PATH, headers=token, **body), 403, "ROLE_FORBIDDEN",
                 "Your account role cannot access this operation.")
    # Revocation under the existing JWT design means the token subject no longer resolves.
    with migrated_database.begin() as connection:
        connection.execute(delete(User).where(User.id == player))
    assert_error(await client.request(verb, PATH, headers=token, **body), 401, "INVALID_TOKEN",
                 "The access token is invalid.", 'Bearer error="invalid_token"')
    assert not calls
    assert methods(migrated_database) == []


@pytest.mark.parametrize("body", [
    b"", b"null", b"[]", b'"method"', b'{"card_number":"4111111111111111"}',
    b'{"cvv":"999"}', b'{"expiry":"01/99"}', b'{"provider_reference":"private-supplied-reference"}',
    b'{"outcome":"success"}', b'{"player_id":"other"}', b'{"unexpected":{"nested":"private"}}',
    b'{"4111111111111111":true}',
])
async def test_rejects_nonempty_objects_and_nonobject_bodies_without_echoing_input(
    client, migrated_database, actors, body, caplog, monkeypatch,
):
    calls = []
    monkeypatch.setattr(payment_provider, "token_urlsafe", calls.append)
    response = await client.post(
        PATH, content=body, headers={**bearer(actors[0]), "Content-Type": "application/json"},
    )
    assert_error(response, 422, "VALIDATION_ERROR", "Check the request input.")
    assert CARD_SENTINEL not in caplog.text
    assert not calls
    assert methods(migrated_database) == []


async def test_malformed_json_has_sanitized_error(client, actors, caplog):
    response = await client.post(PATH, content=f'{{"cvv":"{CARD_SENTINEL}"',
                                 headers={**bearer(actors[0]), "Content-Type": "application/json"})
    assert_error(response, 400, "MALFORMED_JSON", "The request body is not valid JSON.")
    assert CARD_SENTINEL not in caplog.text


async def test_simulator_failure_returns_sanitized_503_without_writes(client, migrated_database, actors, monkeypatch, caplog):
    def fail(_size):
        raise OSError(PRIVATE_REFERENCE)

    monkeypatch.setattr(payment_provider, "token_urlsafe", fail)
    response = await client.post(PATH, headers=bearer(actors[0]), json={})
    assert_error(response, 503, "SIMULATOR_UNAVAILABLE", "The payment simulator is temporarily unavailable.")
    assert PRIVATE_REFERENCE not in caplog.text
    assert methods(migrated_database) == []


async def test_persistence_failure_rolls_back_without_leaking_details(client, migrated_database, actors, monkeypatch, caplog):
    player = actors[0]
    monkeypatch.setattr(payment_provider, "token_urlsafe", lambda _size: PRIVATE_REFERENCE)
    created = await client.post(PATH, headers=bearer(player), json={})
    assert created.status_code == 201
    # A duplicate provider reference fails the real unique constraint during commit.
    duplicate = await client.post(PATH, headers=bearer(player), json={})
    assert_error(duplicate, 500, "INTERNAL_ERROR", "An unexpected error occurred.")
    assert PRIVATE_REFERENCE not in caplog.text
    listed = await client.get(PATH, headers=bearer(player))
    assert listed.json() == {"data": [created.json()["data"]]}
    assert len(methods(migrated_database)) == 1


@pytest.fixture
def install_role_changing_provider(migrated_database, actors, monkeypatch):
    player, _, _, venue = actors

    class RoleChangingProvider(payment_provider.SimulatedPaymentProvider):
        def register_method(self) -> str:
            assert migrated_database.pool.checkedout() == 0
            with migrated_database.begin() as connection:
                connection.execute(update(User).where(User.id == player).values(
                    role="venue_manager", authorized_venue_id=venue,
                ))
            return PRIVATE_REFERENCE

    monkeypatch.setattr(main, "SimulatedPaymentProvider", RoleChangingProvider)


async def test_provider_runs_outside_transaction_and_role_is_rechecked_after_call(
    install_role_changing_provider, client, migrated_database, actors,
):
    response = await client.post(PATH, headers=bearer(actors[0]), json={})
    assert_error(response, 403, "ROLE_FORBIDDEN", "Your account role cannot access this operation.")
    assert methods(migrated_database) == []


async def test_lost_post_response_can_be_recovered_before_deliberate_registration(client, migrated_database, actors):
    headers = bearer(actors[0])

    async def lose_response(scope, receive, send):
        async def disconnect_after_commit(message):
            if message["type"] == "http.response.start":
                assert message["status"] == 201
                raise httpx.ReadTimeout("registration response lost")
            await send(message)

        await main.app(scope, receive, disconnect_after_commit)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=lose_response), base_url="http://test.invalid",
    ) as unreliable:
        with pytest.raises(httpx.ReadTimeout):
            await unreliable.post(PATH, headers=headers, json={})

    recovered = await client.get(PATH, headers=headers)
    assert recovered.status_code == 200
    original, = recovered.json()["data"]
    assert len(methods(migrated_database)) == 1

    new = await client.post(PATH, headers=headers, json={})
    assert new.status_code == 201
    assert new.json()["data"]["id"] != original["id"]
    assert (await client.get(PATH, headers=headers)).json() == {"data": [original, new.json()["data"]]}
    assert len({row.provider_reference for row in methods(migrated_database)}) == 2
