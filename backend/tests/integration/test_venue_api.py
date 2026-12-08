from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from fastapi import APIRouter, Depends, FastAPI
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import main
from app.api.authentication import require_player, require_venue_manager
from app.api.errors import VersionedRoute
from app.authentication.passwords import hash_password
from app.authentication.service import Account
from app.authentication.tokens import AccessTokens
from app.config import load_settings
from app.data_access.demo import DEMO_FACILITIES
from app.data_access.models import Court, User, Venue
from app.provision_demo import provision_demo
from app.venue import service


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
SELECTION = "/api/v1/me/venue"


@pytest.fixture
def managers(migrated_database: Engine) -> dict[str, SecretStr]:
    passwords = {entry.manager_email: token_urlsafe(24) for entry in DEMO_FACILITIES}
    assert provision_demo(migrated_database, passwords) == 2
    return {email: SecretStr(password) for email, password in passwords.items()}


async def login(client: httpx.AsyncClient, email: str, password: str) -> dict[str, str]:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": f'Bearer {response.json()["data"]["access_token"]}'}


async def player_login(client: httpx.AsyncClient) -> tuple[UUID, dict[str, str]]:
    password = token_urlsafe(24)
    response = await client.post(
        "/api/v1/auth/register", json={"email": "player@example.test", "password": password},
    )
    assert response.status_code == 201
    return UUID(response.json()["data"]["id"]), await login(client, "player@example.test", password)


def assert_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    error = response.json()["error"]
    assert set(error) == {"code", "message"}
    assert (error["code"], type(error["message"])) == (code, str)


def facilities_snapshot(engine: Engine) -> tuple[list, list, list]:
    tables = [model.__table__ for model in (User, Venue, Court)]
    with Session(engine) as session:
        users, venues, courts = [
            session.execute(select(table).order_by(table.c.id)).all() for table in tables
        ]
    return users, venues, courts


async def test_provisioned_managers_only_see_their_venues_and_ordered_public_courts(
    client: httpx.AsyncClient, migrated_database: Engine, managers: dict[str, SecretStr],
) -> None:
    harbor, meadow = DEMO_FACILITIES
    additional_ids = sorted([uuid4(), uuid4()])
    with Session(migrated_database) as session, session.begin():
        session.add_all([
            Court(id=court_id, venue_id=harbor.identity("venue"), label="Annex",
                  kind="court", sport_type="descriptive-only", participant_capacity=25)
            for court_id in reversed(additional_ids)
        ])

    before = facilities_snapshot(migrated_database)
    for own, other in [(harbor, meadow), (meadow, harbor)]:
        headers = await login(client, own.manager_email, managers[own.manager_email].get_secret_value())
        response = await client.get(
            SELECTION, headers=headers, params={"venue_id": str(other.identity("venue"))},
        )
        assert response.status_code == 200
        expected_courts = [
            {"id": str(court_id), "label": "Annex", "kind": "court"}
            for court_id in (additional_ids if own == harbor else [])
        ] + [{"id": str(own.identity("court")), "label": own.court_label, "kind": own.court_kind}]
        assert response.json() == {
            "data": {
                "venue": {"id": str(own.identity("venue")), "name": own.venue_name,
                          "location": own.location},
                "supported_sports": [own.sport],
                "courts": expected_courts,
            },
        }
        assert str(other.identity("court")) not in response.text

    assert facilities_snapshot(migrated_database) == before
    assert migrated_database.pool.checkedout() == 0


async def test_multiple_managers_share_venue_with_empty_collections(
    client: httpx.AsyncClient, migrated_database: Engine,
) -> None:
    venue_id = uuid4()
    credential_pairs = [(f"manager{n}@example.test", token_urlsafe(24)) for n in range(2)]
    with Session(migrated_database) as session, session.begin():
        session.add(Venue(id=venue_id, name="Empty venue", location="Odense"))
        session.flush()
        session.add_all([
            User(id=uuid4(), email=email, password_hash=hash_password(password),
                 role="venue_manager", authorized_venue_id=venue_id)
            for email, password in credential_pairs
        ])
    for email, password in credential_pairs:
        headers = await login(client, email, password)
        response = await client.get(SELECTION, headers=headers)
        assert response.status_code == 200
        assert response.json() == {
            "data": {
                "venue": {"id": str(venue_id), "name": "Empty venue", "location": "Odense"},
                "supported_sports": [],
                "courts": [],
            },
        }


def signed_context(account_id: UUID, role: str, venue_id: UUID) -> dict[str, str]:
    settings = load_settings().jwt_settings()
    token = jwt.encode(
        {"sub": str(account_id), "iss": settings.issuer, "aud": settings.audience,
         "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
         "role": role, "authorized_venue_id": str(venue_id)},
        settings.signing_key.get_secret_value(), algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


async def test_assignment_role_and_deletion_take_effect_for_original_token(
    client: httpx.AsyncClient, migrated_database: Engine, managers: dict[str, SecretStr],
) -> None:
    harbor, meadow = DEMO_FACILITIES
    account_id = harbor.identity("manager")
    headers = await login(client, harbor.manager_email, managers[harbor.manager_email].get_secret_value())
    assert (await client.get(SELECTION, headers=headers)).json()["data"]["venue"]["id"] == str(
        harbor.identity("venue")
    )
    with Session(migrated_database) as session, session.begin():
        session.get_one(User, account_id).authorized_venue_id = meadow.identity("venue")

    stale = signed_context(account_id, "venue_manager", harbor.identity("venue"))
    for request_headers in (headers, stale):
        response = await client.get(SELECTION, headers=request_headers)
        assert response.status_code == 200
        assert response.json()["data"]["venue"]["id"] == str(meadow.identity("venue"))
        assert [court["id"] for court in response.json()["data"]["courts"]] == [
            str(meadow.identity("court"))
        ]
        assert str(harbor.identity("court")) not in response.text

    with Session(migrated_database) as session, session.begin():
        user = session.get_one(User, account_id)
        user.role, user.authorized_venue_id = "player", None
    for request_headers in (headers, stale):
        response = await client.get(SELECTION, headers=request_headers)
        assert_error(response, 403, "ROLE_FORBIDDEN")
        assert "WWW-Authenticate" not in response.headers

    with Session(migrated_database) as session, session.begin():
        session.delete(session.get_one(User, account_id))
    for request_headers in (headers, stale):
        deleted = await client.get(SELECTION, headers=request_headers)
        assert_error(deleted, 401, "INVALID_TOKEN")
        assert deleted.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'


async def test_player_cannot_select_a_venue(
    client: httpx.AsyncClient, managers: dict[str, SecretStr],
) -> None:
    account_id, headers = await player_login(client)
    venue = DEMO_FACILITIES[0]
    stale = signed_context(account_id, "venue_manager", venue.identity("venue"))
    for request_headers in (headers, stale):
        response = await client.get(
            SELECTION, headers=request_headers,
            params={"venue_id": str(venue.identity("venue")), "court_id": str(venue.identity("court"))},
        )
        assert_error(response, 403, "ROLE_FORBIDDEN")
        assert "WWW-Authenticate" not in response.headers


@pytest.mark.parametrize("authentication", ["missing", "malformed", "expired"])
async def test_selection_preserves_bearer_errors(
    client: httpx.AsyncClient, authentication: str,
) -> None:
    headers = {}
    if authentication == "malformed":
        headers = {"Authorization": "Bearer malformed"}
    if authentication == "expired":
        tokens = AccessTokens(
            load_settings().jwt_settings(), clock=lambda: datetime(2020, 1, 1, tzinfo=UTC),
        )
        headers = {"Authorization": f"Bearer {tokens.issue(uuid4())}"}
    response = await client.get(SELECTION, headers=headers)
    if authentication == "missing":
        assert_error(response, 401, "AUTH_REQUIRED")
        assert response.headers["WWW-Authenticate"] == "Bearer"
    else:
        assert_error(response, 401, "INVALID_TOKEN")
        assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'


async def test_role_guards_authenticate_against_current_database_role(
    client: httpx.AsyncClient, managers: dict[str, SecretStr],
) -> None:
    # This app exists only in the test. The production router exposes neither route.
    role_app = FastAPI()
    role_app.state.authentication = main.app.state.authentication
    router = APIRouter(prefix="/test-role-guards", route_class=VersionedRoute)

    @router.get("/player")
    def player(account: Annotated[Account, Depends(require_player)]) -> dict[str, str]:
        return {"role": account.role}

    @router.get("/manager")
    def manager(account: Annotated[Account, Depends(require_venue_manager)]) -> dict[str, str]:
        return {"role": account.role}

    role_app.include_router(router)
    player_id, player_headers = await player_login(client)
    harbor = DEMO_FACILITIES[0]
    manager_headers = await login(
        client, harbor.manager_email, managers[harbor.manager_email].get_secret_value(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=role_app), base_url="http://test.invalid/test-role-guards/",
    ) as guards:
        for allowed, forbidden, headers, role in (
            ("player", "manager", player_headers, "player"),
            ("manager", "player", manager_headers, "venue_manager"),
        ):
            allowed_response = await guards.get(allowed, headers=headers)
            assert allowed_response.status_code == 200
            assert allowed_response.json() == {"role": role}
            assert_error(await guards.get(forbidden, headers=headers), 403, "ROLE_FORBIDDEN")
        stale = signed_context(player_id, "venue_manager", harbor.identity("venue"))
        assert_error(await guards.get("manager", headers=stale), 403, "ROLE_FORBIDDEN")
        for path in ("player", "manager"):
            missing = await guards.get(path)
            assert_error(missing, 401, "AUTH_REQUIRED")
            assert missing.headers["WWW-Authenticate"] == "Bearer"
            malformed = await guards.get(path, headers={"Authorization": "Bearer malformed"})
            assert_error(malformed, 401, "INVALID_TOKEN")
            assert malformed.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'


async def test_court_lookup_scopes_both_managers_and_preserves_caller_transaction(
    client: httpx.AsyncClient, migrated_database: Engine, managers: dict[str, SecretStr],
) -> None:
    player_id, _ = await player_login(client)
    harbor, meadow = DEMO_FACILITIES
    with Session(migrated_database) as session, session.begin():
        transaction = session.get_transaction()
        for own, other in [(harbor, meadow), (meadow, harbor)]:
            manager_id = own.identity("manager")
            court = service.resolve_authorized_court(session, manager_id, own.identity("court"))
            assert (court.id, court.venue_id) == (own.identity("court"), own.identity("venue"))
            errors = []
            for inaccessible in (other.identity("court"), uuid4()):
                with pytest.raises(service.CourtNotFound) as failure:
                    service.resolve_authorized_court(session, manager_id, inaccessible)
                errors.append(failure.value.args)
            assert errors[0] == errors[1]
        with pytest.raises(service.VenueRoleForbidden):
            service.resolve_authorized_court(session, player_id, harbor.identity("court"))

        # A change in the caller's transaction determines the new scope without a commit.
        session.get_one(User, harbor.identity("manager")).authorized_venue_id = meadow.identity("venue")
        with pytest.raises(service.CourtNotFound):
            service.resolve_authorized_court(session, harbor.identity("manager"), harbor.identity("court"))
        assert service.resolve_authorized_court(
            session, harbor.identity("manager"), meadow.identity("court"),
        ).venue_id == meadow.identity("venue")
        assert session.get_transaction() is transaction and transaction.is_active
        with Session(migrated_database) as reader:
            assert reader.get_one(User, harbor.identity("manager")).authorized_venue_id == harbor.identity("venue")


@pytest.mark.parametrize("failure_mode,status,code", [
    ("invalid-assignment", 403, "VENUE_ACCESS_DENIED"),
    ("database-outage", 503, "TEMPORARILY_UNAVAILABLE"),
    ("internal", 500, "INTERNAL_ERROR"),
])
async def test_venue_failures_use_sanitized_errors_and_release_connections(
    client: httpx.AsyncClient, migrated_database: Engine, managers: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    failure_mode: str, status: int, code: str,
) -> None:
    harbor, meadow = DEMO_FACILITIES
    password = managers[harbor.manager_email].get_secret_value()
    headers = await login(client, harbor.manager_email, password)
    with Session(migrated_database) as session:
        stored_hash = session.get_one(User, harbor.identity("manager")).password_hash
    signing_secret = load_settings().jwt_signing_secret.get_secret_value()
    sensitive_details = (
        headers["Authorization"].removeprefix("Bearer "),
        password, stored_hash, signing_secret, meadow.venue_name, str(meadow.identity("court")),
    )
    original_query = service.find_account_facilities

    def fail_after_read(*args, **kwargs):
        original_query(*args, **kwargs)
        if failure_mode == "invalid-assignment":
            return [("venue_manager", None, None)]
        if failure_mode == "database-outage":
            raise OperationalError("private query", {"details": sensitive_details}, RuntimeError())
        raise RuntimeError(sensitive_details)

    monkeypatch.setattr(service, "find_account_facilities", fail_after_read)
    with caplog.at_level("INFO"):
        response = await client.get(SELECTION, headers=headers)
    assert_error(response, status, code)
    assert "WWW-Authenticate" not in response.headers
    assert all(value not in response.text + caplog.text for value in (*sensitive_details, "private query"))
    assert migrated_database.pool.checkedout() == 0
