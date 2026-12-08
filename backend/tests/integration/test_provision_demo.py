import warnings
from concurrent.futures import ThreadPoolExecutor
from getpass import GetPassWarning
from secrets import token_hex, token_urlsafe
from uuid import uuid4

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app import provision_demo
from app.authentication.passwords import InvalidPassword, hash_password, verify_password
from app.data_access.demo import DEMO_FACILITIES, ProvisioningConflict
from app.data_access.models import Court, User, Venue


pytestmark = pytest.mark.postgres


@pytest.fixture
def credentials() -> dict[str, str]:
    return {facility.manager_email: token_urlsafe(24) for facility in DEMO_FACILITIES}


def test_provision_command_creates_two_facilities_and_preserves_existing_credentials(
    migrated_database: Engine, credentials: dict[str, str], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> None:
    unrelated_id = uuid4()
    with Session(migrated_database) as session, session.begin():
        session.add(Venue(id=unrelated_id, name="Unrelated venue", location="Odense"))

    prompts = iter(credentials.values())
    monkeypatch.setattr(provision_demo, "getpass", lambda _prompt: next(prompts))
    assert provision_demo.main() == 0
    password_hashes = {}
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(Venue)) == 3
        assert session.scalar(select(func.count()).select_from(Court)) == 2
        assert session.scalar(select(func.count()).select_from(User)) == 2
        for facility in DEMO_FACILITIES:
            venue = session.get_one(Venue, facility.identity("venue"))
            court = session.get_one(Court, facility.identity("court"))
            manager = session.get_one(User, facility.identity("manager"))
            assert court.venue_id == manager.authorized_venue_id == venue.id
            assert venue.supported_sports == [facility.sport]
            assert court.sport_type == facility.sport
            assert (manager.email, manager.role) == (facility.manager_email, "venue_manager")
            assert manager.password_hash.startswith("$argon2id$")
            assert verify_password(credentials[manager.email], manager.password_hash)
            assert credentials[manager.email] not in manager.password_hash
            assert manager.password_hash not in repr(manager)
            password_hashes[manager.id] = manager.password_hash

    new_credentials = {email: token_urlsafe(24) for email in credentials}
    prompts = iter(new_credentials.values())
    assert provision_demo.main() == 0
    with Session(migrated_database) as session:
        assert session.scalar(select(func.count()).select_from(Venue)) == 3
        assert session.scalar(select(func.count()).select_from(Court)) == 2
        assert session.get_one(Venue, unrelated_id).name == "Unrelated venue"
        assert dict(session.execute(select(User.id, User.password_hash)).tuples().all()) == password_hashes
        for manager in session.scalars(select(User)):
            facility = next(entry for entry in DEMO_FACILITIES if entry.manager_email == manager.email)
            assert manager.authorized_venue_id == facility.identity("venue")
            assert not verify_password(new_credentials[manager.email], manager.password_hash)

    output = capsys.readouterr()
    assert "Managers created: 2" in output.out
    assert "Managers created: 0" in output.out
    assert not output.err
    for secret in (*credentials.values(), *new_credentials.values(), *password_hashes.values()):
        assert secret not in output.out + caplog.text


@pytest.mark.parametrize("invalid", [False, True])
def test_incomplete_or_invalid_credentials_cannot_provision(
    migrated_database: Engine, credentials: dict[str, str], invalid: bool
) -> None:
    email = DEMO_FACILITIES[1].manager_email
    if invalid:
        credentials[email] = token_urlsafe(8)
    else:
        del credentials[email]
    with pytest.raises((InvalidPassword, provision_demo.ProvisioningError)):
        provision_demo.provision_demo(migrated_database, credentials)
    with Session(migrated_database) as session:
        assert not session.scalars(select(Venue)).all()
        assert not session.scalars(select(Court)).all()
        assert not session.scalars(select(User)).all()


@pytest.mark.parametrize("conflict", ["email", "id", "assignment"])
def test_conflicting_account_rolls_back_seed_and_keeps_original(
    migrated_database: Engine, credentials: dict[str, str], conflict: str
) -> None:
    facility = DEMO_FACILITIES[1]
    existing_email = facility.manager_email if conflict != "id" else "other@example.test"
    existing_id = facility.identity("manager") if conflict != "email" else uuid4()
    existing_hash = hash_password(token_urlsafe(24))
    existing_venue = uuid4()
    with Session(migrated_database) as session, session.begin():
        session.add(Venue(id=existing_venue, name="Existing venue", location="Odense"))
        session.flush()
        session.add(
            User(
                id=existing_id, email=existing_email, role="venue_manager",
                authorized_venue_id=existing_venue, password_hash=existing_hash,
            )
        )

    with pytest.raises(ProvisioningConflict, match="manager identity"):
        provision_demo.provision_demo(migrated_database, credentials)
    with Session(migrated_database) as session:
        manager = session.scalars(select(User)).one()
        assert (manager.id, manager.email, manager.authorized_venue_id, manager.password_hash) == (
            existing_id, existing_email, existing_venue, existing_hash
        )
        assert session.scalars(select(Venue.id)).one() == existing_venue
        assert not session.scalars(select(Court)).all()


def test_concurrent_provisioning_runs_create_one_set(
    migrated_database: Engine, credentials: dict[str, str]
) -> None:
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(
            provision_demo.provision_demo, [migrated_database] * 2, [credentials] * 2
        ))
    assert sorted(results) == [0, 2]


def test_command_refuses_unverified_disposable_database(
    migrated_database: Engine, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LINEUP_TEST_DB_TOKEN", token_urlsafe(10))
    monkeypatch.setattr(provision_demo, "getpass", lambda _prompt: pytest.fail("unexpected prompt"))
    assert provision_demo.main() == 1
    assert "LINEUP_TEST_DB_TOKEN is required" in capsys.readouterr().err
    with Session(migrated_database) as session:
        assert not session.scalars(select(Venue)).all()


def test_command_checks_disposable_database_marker(
    migrated_database: Engine, credentials: dict[str, str], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LINEUP_TEST_DB_TOKEN", token_hex(16))
    prompts = iter(credentials.values())
    monkeypatch.setattr(provision_demo, "getpass", lambda _prompt: next(prompts))
    assert provision_demo.main() == 1
    assert "did not reach an authorized PostgreSQL 18 database" in capsys.readouterr().err
    with Session(migrated_database) as session:
        assert not session.scalars(select(Venue)).all()


def test_command_fails_closed_when_hidden_prompt_is_unavailable(
    migrated_database: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unprotected_prompt(_prompt: str) -> str:
        warnings.warn("Password input would be echoed", GetPassWarning)
        pytest.fail("prompt fell back to echoed input")

    monkeypatch.setattr(provision_demo, "getpass", unprotected_prompt)
    assert provision_demo.main() == 1
    assert "non-echoing password input" in capsys.readouterr().err
    with Session(migrated_database) as session:
        assert not session.scalars(select(User)).all()


def test_command_rejects_other_environments_before_prompting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(provision_demo, "getpass", lambda _prompt: pytest.fail("unexpected prompt"))
    assert provision_demo.main() == 1
    assert "requires APP_ENV=development or APP_ENV=test" in capsys.readouterr().err
