from collections.abc import Iterator
from secrets import token_urlsafe
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Connection, Engine, Table, delete, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.authentication.passwords import hash_password
from app.data_access.models import Court, User, Venue, normalize_email


pytestmark = pytest.mark.postgres

venues = Venue.__table__
users = User.__table__
courts = Court.__table__


@pytest.fixture
def connection(migrated_database: Engine) -> Iterator[Connection]:
    with migrated_database.connect() as connection:
        yield connection


@pytest.fixture
def venue_id(connection: Connection) -> UUID:
    identity = uuid4()
    connection.execute(insert(venues).values(id=identity, name="Test venue", location="Odense"))
    return identity


@pytest.fixture(scope="module")
def generated_hash() -> SecretStr:
    return SecretStr(hash_password(token_urlsafe(24)))


def insert_user(
    connection: Connection, generated_hash: SecretStr, **overrides: Any
) -> None:
    values = {"id": uuid4(), "email": "valid@example.test", "role": "player",
              "password_hash": generated_hash.get_secret_value()}
    connection.execute(insert(users).values(values | overrides))


def test_valid_player_manager_and_optional_facility_data(
    connection: Connection, venue_id: UUID, generated_hash: SecretStr
) -> None:
    insert_user(connection, generated_hash)
    insert_user(connection, generated_hash, email="manager@example.test",
                role="venue_manager", authorized_venue_id=venue_id)
    assert connection.execute(
        select(users.c.role, users.c.authorized_venue_id).order_by(users.c.role)
    ).all() == [
        ("player", None), ("venue_manager", venue_id)
    ]
    assert connection.execute(
        select(venues.c.contact_information, venues.c.supported_sports)
    ).one() == (None, [])
    connection.execute(insert(courts).values(id=uuid4(), venue_id=venue_id, label="Pitch", kind="field"))
    assert connection.execute(
        select(courts.c.sport_type, courts.c.participant_capacity)
    ).one() == (None, None)


@pytest.mark.parametrize(
    "role,assignment,state,constraint",
    [
        ("player", "existing", "23514", "ck_users_role_venue"),
        ("venue_manager", "missing", "23514", "ck_users_role_venue"),
        ("administrator", "existing", "23514", "ck_users_role_venue"),
        ("venue_manager", "unknown", "23503", "fk_users_authorized_venue"),
    ],
)
def test_rejects_invalid_role_and_assignment(
    connection: Connection, venue_id: UUID, generated_hash: SecretStr, role: str, assignment: str,
    state: str, constraint: str,
) -> None:
    assignments = {"existing": venue_id, "missing": None, "unknown": uuid4()}
    with pytest.raises(IntegrityError) as failure:
        insert_user(connection, generated_hash, role=role, authorized_venue_id=assignments[assignment])
    assert failure.value.orig.sqlstate == state
    assert failure.value.orig.diag.constraint_name == constraint


def test_normalized_email_is_unique(connection: Connection, generated_hash: SecretStr) -> None:
    with Session(bind=connection) as session:
        first = normalize_email(session, " MÉADOW@EXAMPLE.TEST ")
        second = normalize_email(session, "\tMéadow@example.test\u00A0")
    assert first == second == "méadow@example.test"
    insert_user(connection, generated_hash, email=first)
    with pytest.raises(IntegrityError) as failure:
        insert_user(connection, generated_hash, email=second)
    assert failure.value.orig.sqlstate == "23505"
    assert failure.value.orig.diag.constraint_name == "uq_users_email"


@pytest.mark.parametrize("email", ["UPPER@example.test", " player@example.test", "player@example.test\t",
                                 "\u3000player@example.test", "İ@example.test", "ΟΣ@example.test"])
def test_direct_insert_rejects_noncanonical_email(
    connection: Connection, generated_hash: SecretStr, email: str
) -> None:
    with pytest.raises(IntegrityError) as failure:
        insert_user(connection, generated_hash, email=email)
    assert failure.value.orig.sqlstate == "23514"
    assert failure.value.orig.diag.constraint_name == "ck_users_email_normalized"


def test_unicode_normalization_agrees_with_persistence(
    connection: Connection, generated_hash: SecretStr
) -> None:
    with Session(bind=connection) as session:
        email = normalize_email(session, "\u0085İΟΣ@EXAMPLE.TEST\u3000")
        assert email == "i\u0307ος@example.test"
        assert normalize_email(session, email) == email
    insert_user(connection, generated_hash, email=email)
    assert connection.scalar(select(users.c.email)) == email


@pytest.mark.parametrize(
    "table,column",
    [
        (venues, "id"), (venues, "name"), (venues, "location"), (venues, "supported_sports"),
        (users, "id"), (users, "email"), (users, "password_hash"), (users, "role"),
        (courts, "id"), (courts, "venue_id"), (courts, "label"), (courts, "kind"),
    ],
)
def test_required_columns_reject_null(
    connection: Connection, venue_id: UUID, generated_hash: SecretStr, table: Table, column: str
) -> None:
    rows = {
        venues: {"id": uuid4(), "name": "Another venue", "location": "Odense"},
        users: {"id": uuid4(), "email": "test@example.test", "role": "player",
                "password_hash": generated_hash.get_secret_value()},
        courts: {"id": uuid4(), "venue_id": venue_id, "label": "Court A", "kind": "court"},
    }
    with pytest.raises(IntegrityError) as failure:
        connection.execute(insert(table).values(rows[table] | {column: None}))
    assert failure.value.orig.sqlstate == "23502"
    assert failure.value.orig.diag.column_name == column


@pytest.mark.parametrize(
    "overrides,state,constraint",
    [
        ({"kind": "arena"}, "23514", "ck_courts_kind"),
        ({"venue_id": uuid4()}, "23503", "fk_courts_venue"),
        ({"participant_capacity": 0}, "23514", "ck_courts_positive_capacity"),
        ({"participant_capacity": -3}, "23514", "ck_courts_positive_capacity"),
    ],
)
def test_rejects_invalid_courts(
    connection: Connection, venue_id: UUID, overrides: dict[str, object],
    state: str, constraint: str,
) -> None:
    values = {"id": uuid4(), "venue_id": venue_id, "label": "Court A", "kind": "court"}
    with pytest.raises(IntegrityError) as failure:
        connection.execute(insert(courts).values(values | overrides))
    assert failure.value.orig.sqlstate == state
    assert failure.value.orig.diag.constraint_name == constraint


def test_court_requires_venue_when_column_is_omitted(connection: Connection) -> None:
    with pytest.raises(IntegrityError) as failure:
        connection.execute(insert(courts).values(id=uuid4(), label="Court A", kind="court"))
    assert failure.value.orig.sqlstate == "23502"
    assert failure.value.orig.diag.column_name == "venue_id"


@pytest.mark.parametrize("reference", ["manager", "court"])
def test_venue_deletion_is_restricted(
    connection: Connection, venue_id: UUID, generated_hash: SecretStr, reference: str
) -> None:
    if reference == "manager":
        insert_user(connection, generated_hash, role="venue_manager", authorized_venue_id=venue_id)
        constraint = "fk_users_authorized_venue"
    else:
        connection.execute(
            insert(courts).values(id=uuid4(), venue_id=venue_id, label="Court A", kind="court")
        )
        constraint = "fk_courts_venue"
    with pytest.raises(IntegrityError) as failure:
        connection.execute(delete(venues).where(venues.c.id == venue_id))
    assert failure.value.orig.sqlstate == "23001"  # PostgreSQL restrict_violation
    assert failure.value.orig.diag.constraint_name == constraint
