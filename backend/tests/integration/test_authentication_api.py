import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from secrets import token_hex, token_urlsafe
from threading import Barrier
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import main
from app.authentication import service
from app.authentication.passwords import hash_password, verify_password
from app.authentication.tokens import AccessTokens
from app.config import load_settings
from app.data_access.demo import DEMO_FACILITIES
from app.data_access.models import User, Venue
from app.provision_demo import provision_demo


pytestmark = [pytest.mark.postgres, pytest.mark.anyio]
REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/me"


@pytest.fixture
async def client(
    migrated_database: Engine, monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[httpx.AsyncClient]:
    # Keep the application lifespan and only substitute the engine with a verified test target.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("JWT_SIGNING_SECRET", token_hex(32))
    monkeypatch.setenv("JWT_ISSUER", "lineup.test")
    monkeypatch.setenv("JWT_AUDIENCE", "lineup-mobile.test")
    monkeypatch.setattr(main, "create_database_engine", lambda _url: migrated_database)
    async with main.app.router.lifespan_context(main.app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test.invalid",
        ) as api:
            yield api


def assert_error(response: httpx.Response, status: int, code: str) -> dict:
    assert response.status_code == status
    content = response.json()
    assert set(content) == {"error"}
    error = content["error"]
    assert set(error) <= {"code", "message", "fields"}
    assert error["code"] == code
    assert isinstance(error["message"], str)
    return error


def assert_account(account: dict, email: str, role: str, venue_id: str | None = None) -> None:
    assert set(account) == {"id", "email", "role", "authorized_venue_id"}
    assert str(UUID(account["id"])) == account["id"]
    assert (account["email"], account["role"], account["authorized_venue_id"]) == (
        email, role, venue_id,
    )


async def test_registers_player_with_canonical_email_and_salted_argon2id(
    client: httpx.AsyncClient, migrated_database: Engine,
) -> None:
    password = f" {token_urlsafe(24)} "
    # PostgreSQL lowercasing preserves the decomposed spelling, even though email-validator
    # can return its own composed spelling.
    email = "me\u0301adow@example.test"
    response = await client.post(
        REGISTER, json={"email": "\u0085ME\u0301ADOW@EXAMPLE.TEST\u3000", "password": password},
    )
    assert response.status_code == 201
    assert set(response.json()) == {"data"}
    account = response.json()["data"]
    assert_account(account, email, "player")
    other = await client.post(REGISTER, json={"email": "other@example.test", "password": password})
    assert other.status_code == 201
    with Session(migrated_database) as session:
        users = {user.email: user for user in session.scalars(select(User))}
        assert set(users) == {email, "other@example.test"}
        stored = users[email]
        assert str(stored.id) == account["id"]
        stored_hash = stored.password_hash
        their_hash = users["other@example.test"].password_hash
        assert stored_hash.startswith("$argon2id$")
        assert stored_hash.split("$")[4] != their_hash.split("$")[4]
        assert verify_password(password, stored_hash)
        assert not verify_password(password.strip(), stored_hash)
        assert password not in stored_hash
        assert stored_hash not in response.text and password not in response.text


async def test_duplicate_canonical_email_returns_409(
    client: httpx.AsyncClient, migrated_database: Engine,
) -> None:
    password = token_urlsafe(24)
    first = await client.post(REGISTER, json={"email": "İ@EXAMPLE.TEST", "password": password})
    assert first.status_code == 201
    second = await client.post(
        REGISTER, json={"email": "\u00a0i\u0307@example.test\t", "password": password},
    )
    assert_error(second, 409, "EMAIL_ALREADY_REGISTERED")
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 1


async def test_concurrent_duplicate_registration_commits_one_account(
    client: httpx.AsyncClient, migrated_database: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    both_requests = Barrier(2, timeout=10)
    original_insert = service.insert_player

    def synchronized_insert(*args, **kwargs):
        both_requests.wait()
        return original_insert(*args, **kwargs)

    monkeypatch.setattr(service, "insert_player", synchronized_insert)
    responses = await asyncio.gather(*[
        client.post(REGISTER, json={"email": "racing@example.test", "password": token_urlsafe(24)})
        for _ in range(2)
    ])
    assert sorted(response.status_code for response in responses) == [201, 409]
    duplicate = next(response for response in responses if response.status_code == 409)
    assert_error(duplicate, 409, "EMAIL_ALREADY_REGISTERED")
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 1


@pytest.mark.parametrize("length,status", [(14, 422), (15, 201), (128, 201), (129, 422)])
async def test_registration_password_bounds(
    client: httpx.AsyncClient, migrated_database: Engine, length: int, status: int,
) -> None:
    password = token_hex(65)[:length]
    response = await client.post(REGISTER, json={"email": "bounds@example.test", "password": password})
    assert response.status_code == status
    if status == 422:
        error = assert_error(response, 422, "VALIDATION_ERROR")
        assert set(error["fields"]) == {"password"}
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(User)) == (1 if status == 201 else 0)


@pytest.mark.parametrize(
    "email", ["plain", "player@@example.test", "player @example.test",
              "nul\x00@example.test", "\ud800@example.test"],
)
async def test_registration_rejects_bad_email(
    client: httpx.AsyncClient, migrated_database: Engine, email: str,
) -> None:
    response = await client.post(
        REGISTER, content=json.dumps({"email": email, "password": token_urlsafe(24)}),
        headers={"Content-Type": "application/json"},
    )
    assert set(assert_error(response, 422, "VALIDATION_ERROR")["fields"]) == {"email"}
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0


@pytest.mark.parametrize("field", ["role", "authorized_venue_id", "id", "password_hash", "unknown"])
async def test_registration_rejects_extra_fields(
    client: httpx.AsyncClient, migrated_database: Engine, field: str,
) -> None:
    response = await client.post(REGISTER, json={
        "email": "extra@example.test", "password": token_urlsafe(24), field: "not-an-input",
    })
    assert "fields" not in assert_error(response, 422, "VALIDATION_ERROR")
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0


async def test_validation_errors_redact_nested_values_unknown_names_and_malformed_json(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture,
) -> None:
    sensitive = token_urlsafe(24)
    key = load_settings().jwt_signing_secret.get_secret_value()
    with caplog.at_level("INFO"):
        invalid = await client.post(
            REGISTER, json={"email": 5, "password": {sensitive: [key]}, sensitive: key},
        )
        malformed = await client.post(
            REGISTER, content=f'{{"password":"{sensitive}"',
            headers={"Content-Type": "application/json"},
        )
        malformed_utf8 = await client.post(
            REGISTER, content=b'{"email":"\xff"}', headers={"Content-Type": "application/json"},
        )
    assert set(assert_error(invalid, 422, "VALIDATION_ERROR")["fields"]) == {"email", "password"}
    assert_error(malformed, 400, "MALFORMED_JSON")
    assert_error(malformed_utf8, 400, "MALFORMED_JSON")
    assert all(value not in invalid.text + malformed.text + malformed_utf8.text + caplog.text
               for value in (sensitive, key))


async def test_player_login_and_me_use_exact_contract_without_writes(
    client: httpx.AsyncClient, migrated_database: Engine,
) -> None:
    candidate = {"email": "player@example.test", "password": token_urlsafe(24)}
    register = await client.post(REGISTER, json=candidate)
    account = register.json()["data"]
    with Session(migrated_database) as session:
        before = session.execute(select(User.password_hash, User.role, User.authorized_venue_id)).one()
    response = await client.post(LOGIN, json=candidate | {"email": "\tPLAYER@EXAMPLE.TEST\u00a0"})
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == {"access_token", "account", "token_type", "expires_in"}
    assert (data["account"], data["token_type"], data["expires_in"]) == (account, "Bearer", 3600)
    me = await client.get(ME, headers={"Authorization": f'bearer {data["access_token"]}'})
    assert me.status_code == 200 and me.json() == {"data": account}
    with Session(migrated_database) as session:
        assert session.execute(select(User.password_hash, User.role, User.authorized_venue_id)).one() == before


async def test_provisioned_manager_login_and_me_use_current_assignment(
    client: httpx.AsyncClient, migrated_database: Engine,
) -> None:
    credentials = {facility.manager_email: token_urlsafe(24) for facility in DEMO_FACILITIES}
    assert provision_demo(migrated_database, credentials) == 2
    email, password = next(iter(credentials.items()))
    response = await client.post(LOGIN, json={"email": email, "password": password})
    assert response.status_code == 200
    account = response.json()["data"]["account"]
    assert_account(account, email, "venue_manager", str(DEMO_FACILITIES[0].identity("venue")))
    with Session(migrated_database) as session, session.begin():
        other_venue = session.scalar(select(Venue.id).where(Venue.id != UUID(account["authorized_venue_id"])))
        user = session.get_one(User, UUID(account["id"]))
        user.authorized_venue_id = other_venue
    # Even signed role and venue claims, if present, cannot override PostgreSQL.
    settings = load_settings().jwt_settings()
    token = jwt.encode(
        {"sub": account["id"], "iss": settings.issuer, "aud": settings.audience,
         "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()), "role": "player",
         "authorized_venue_id": account["authorized_venue_id"]},
        settings.signing_key.get_secret_value(), algorithm="HS256",
    )
    me = await client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json() == {"data": account | {"authorized_venue_id": str(other_venue)}}
    issued_token = response.json()["data"]["access_token"]
    with_original_token = await client.get(ME, headers={"Authorization": f"Bearer {issued_token}"})
    assert with_original_token.json() == me.json()


async def test_login_hides_unknown_accounts_and_malformed_hashes(
    client: httpx.AsyncClient, migrated_database: Engine,
) -> None:
    with Session(migrated_database) as session, session.begin():
        session.add_all([
            User(id=uuid4(), email="known@example.test", password_hash=hash_password(token_urlsafe(24)),
                 role="player"),
            User(id=uuid4(), email="malformed@example.test", password_hash="$argon2id$broken",
                 role="player"),
        ])
    password = token_urlsafe(24)
    responses = [await client.post(LOGIN, json={"email": email, "password": password}) for email in (
        "known@example.test", "missing@example.test", "malformed@example.test",
    )]
    assert all(assert_error(response, 401, "INVALID_CREDENTIALS") == responses[0].json()["error"]
               for response in responses)


@pytest.mark.parametrize("length,code", [(0, "VALIDATION_ERROR"), (1, "INVALID_CREDENTIALS"),
                                       (14, "INVALID_CREDENTIALS"), (129, "VALIDATION_ERROR")])
async def test_login_has_distinct_password_bounds(
    client: httpx.AsyncClient, length: int, code: str,
) -> None:
    response = await client.post(LOGIN, json={
        "email": "absent@example.test", "password": token_hex(65)[:length],
    })
    assert_error(response, 422 if code == "VALIDATION_ERROR" else 401, code)


@pytest.mark.parametrize("value", [None, "", "Basic invalid", "Bearer", "Bearer invalid"])
async def test_me_requires_valid_bearer_authentication(
    client: httpx.AsyncClient, value: str | None,
) -> None:
    headers = {"Authorization": value} if value is not None else {}
    response = await client.get(ME, headers=headers)
    assert_error(response, 401, "AUTH_REQUIRED" if value is None else "INVALID_TOKEN")
    assert response.headers["WWW-Authenticate"] == (
        "Bearer" if value is None else 'Bearer error="invalid_token"'
    )


async def test_me_rejects_nonexistent_account_and_duplicate_headers(client: httpx.AsyncClient) -> None:
    token = AccessTokens(load_settings().jwt_settings()).issue(uuid4())
    header = ("Authorization", f"Bearer {token}")
    for headers in ([header], [header, header]):
        response = await client.get(ME, headers=headers)
        assert_error(response, 401, "INVALID_TOKEN")
        assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
        assert token not in response.text


async def test_me_rejects_a_token_after_account_deletion(
    client: httpx.AsyncClient, migrated_database: Engine, caplog: pytest.LogCaptureFixture,
) -> None:
    password = token_urlsafe(24)
    credentials = {"email": "deleted@example.test", "password": password}
    with caplog.at_level("INFO"):
        registered = await client.post(REGISTER, json=credentials)
        assert registered.status_code == 201
        logged_in = await client.post(LOGIN, json=credentials)
        assert logged_in.status_code == 200
        token = logged_in.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.get(ME, headers=headers)).status_code == 200
        with Session(migrated_database) as session, session.begin():
            user = session.get_one(User, UUID(registered.json()["data"]["id"]))
            session.delete(user)
        response = await client.get(ME, headers=headers)
    assert_error(response, 401, "INVALID_TOKEN")
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    assert all(value not in response.text + caplog.text for value in (password, token))


async def test_database_unavailability_and_unrelated_integrity_errors_are_sanitized(
    client: httpx.AsyncClient, migrated_database: Engine, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    password = token_urlsafe(24)
    credentials = {"email": "original@example.test", "password": password}
    registered = await client.post(REGISTER, json=credentials)
    assert registered.status_code == 201
    account_id = UUID(registered.json()["data"]["id"])
    monkeypatch.setattr(service, "uuid4", lambda: account_id)
    collision = await client.post(REGISTER, json=credentials | {"email": "collision@example.test"})
    assert_error(collision, 500, "INTERNAL_ERROR")
    with Session(migrated_database) as session:
        user = session.scalars(select(User)).one()
        assert user.email == credentials["email"]
        stored_hash = user.password_hash

    def unavailable(*_args):
        raise OperationalError("private query", {"password": password}, RuntimeError(stored_hash))

    monkeypatch.setattr(service, "find_account_for_login", unavailable)
    outage = await client.post(LOGIN, json=credentials)
    assert_error(outage, 503, "TEMPORARILY_UNAVAILABLE")
    assert all(value not in collision.text + outage.text + caplog.text
               for value in (password, stored_hash, "private query"))
    assert migrated_database.pool.checkedout() == 0
