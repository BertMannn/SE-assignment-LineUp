from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, delete, event, func, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import ActivityAvailability, read_activity_availability
from app.data_access.activities import read_availability_facts
from app.data_access.models import Activity, Court, Enrollment, PaymentMethod, User, Venue


pytestmark = pytest.mark.postgres
ACTIVITIES = Activity.__table__
ENROLLMENTS = Enrollment.__table__
METHODS = PaymentMethod.__table__
DEADLINE = datetime(2026, 12, 8, 12, tzinfo=UTC)
BEFORE = DEADLINE - timedelta(microseconds=1)
ACCEPTED = DEADLINE - timedelta(hours=1)
TERMINAL_STATES = ("cancelled_by_player", "removed_for_payment_failure", "cancelled_by_activity")


@dataclass(frozen=True)
class SeedData:
    activities: tuple[UUID, UUID, UUID]
    players: tuple[UUID, UUID, UUID]
    methods: tuple[UUID, UUID, UUID]


def seed_activity_data(connection: Connection) -> tuple[tuple[UUID, UUID, UUID], tuple[UUID, UUID, UUID]]:
    venue, court = uuid4(), uuid4()
    connection.execute(Venue.__table__.insert(), {"id": venue, "name": "Hall", "location": "Odense"})
    connection.execute(Court.__table__.insert(), {
        "id": court, "venue_id": venue, "label": "First", "kind": "court",
    })
    players = (uuid4(), uuid4(), uuid4())
    connection.execute(User.__table__.insert(), [
        {"id": player, "email": f"{player}@example.test", "password_hash": "fixture", "role": "player"}
        for player in players
    ])
    activities = (uuid4(), uuid4(), uuid4())
    for hours, activity_id in enumerate(activities, start=1):
        connection.execute(ACTIVITIES.insert(), {
            "id": activity_id, "court_id": court, "sport": "badminton",
            "starts_at": DEADLINE + timedelta(hours=hours),
            "ends_at": DEADLINE + timedelta(hours=hours + 1),
            "enrollment_deadline_at": DEADLINE, "cancellation_deadline_at": DEADLINE,
            "minimum_participants": 1, "maximum_participants": 2, "price_minor": 0,
            "confirmation_state": "pending",
        })
    return activities, players


def method_values(player_id: UUID) -> dict:
    method_id = uuid4()
    return {
        "id": method_id, "player_id": player_id,
        "provider_reference": f"fixture-ref:{method_id}", "registered_at": BEFORE,
    }


@pytest.fixture
def seed_data(migrated_database: Engine) -> SeedData:
    with migrated_database.begin() as connection:
        activities, players = seed_activity_data(connection)
        first, second, third = (method_values(player) for player in players)
        connection.execute(METHODS.insert(), [first, second, third])
    return SeedData(activities, players, (first["id"], second["id"], third["id"]))


def enrollment_values(seed: SeedData, player: int = 0, activity: int = 0, **changes) -> dict:
    return {
        "id": uuid4(), "activity_id": seed.activities[activity], "player_id": seed.players[player],
        "payment_method_id": seed.methods[player], "participation_state": "holding_place",
        "accepted_at": ACCEPTED, "ended_at": None,
    } | changes


def test_availability_revision_preserves_existing_rows_and_activity_constraints(
    postgres_engine: Engine, alembic_config: Config,
) -> None:
    with postgres_engine.connect() as connection, connection.begin() as transaction:
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, "0002_activity_schedule")
        activities, players = seed_activity_data(connection)
        base_tables = (User.__table__, Venue.__table__, Court.__table__, ACTIVITIES)
        original_rows = {
            table: connection.execute(select(table).order_by(table.c.id)).all() for table in base_tables
        }

        catalog = """
            SELECT oid, conname, pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conrelid = 'activities'::regclass ORDER BY oid
        """
        constraints = connection.exec_driver_sql(catalog).all()
        assert any(row.conname == "ex_activities_court_schedule" for row in constraints)
        extension = "SELECT oid FROM pg_extension WHERE extname = 'btree_gist'"
        extension_oid = connection.exec_driver_sql(extension).scalar_one()

        command.upgrade(alembic_config, "0003_availability_data")
        methods = [method_values(player) for player in players]
        connection.execute(METHODS.insert(), methods)
        first, second, third = (method["id"] for method in methods)
        seed = SeedData(activities, players, (first, second, third))
        connection.execute(ENROLLMENTS.insert(), enrollment_values(seed))
        expected = set(inspect(connection).get_table_names())
        for operation, target, tables in (
            (command.downgrade, "0002_activity_schedule", expected - {"enrollments", "payment_methods"}),
            (command.upgrade, "0003_availability_data", expected),
        ):
            operation(alembic_config, target)
            assert set(inspect(connection).get_table_names()) == tables
            assert connection.exec_driver_sql(catalog).all() == constraints
            assert connection.exec_driver_sql(extension).scalar_one() == extension_oid
            for table, rows in original_rows.items():
                assert connection.execute(select(table).order_by(table.c.id)).all() == rows
        assert connection.scalar(select(func.count()).select_from(METHODS)) == 0
        assert connection.scalar(select(func.count()).select_from(ENROLLMENTS)) == 0
        transaction.rollback()


@pytest.mark.parametrize("table,columns,foreign_keys,indexes", [
    (METHODS, [
        ("id", "UUID", False), ("player_id", "UUID", False), ("provider_reference", "TEXT", False),
        ("registered_at", "TIMESTAMP WITH TIME ZONE", False),
    ], {("player_id",): ("users", ("id",))}, {"ix_payment_methods_player_id": (["player_id"], False, None)}),
    (ENROLLMENTS, [
        ("id", "UUID", False), ("activity_id", "UUID", False), ("player_id", "UUID", False),
        ("payment_method_id", "UUID", False), ("participation_state", "TEXT", False),
        ("accepted_at", "TIMESTAMP WITH TIME ZONE", False), ("ended_at", "TIMESTAMP WITH TIME ZONE", True),
    ], {
        ("activity_id",): ("activities", ("id",)), ("player_id",): ("users", ("id",)),
        ("payment_method_id", "player_id"): ("payment_methods", ("id", "player_id")),
    }, {
        "ix_enrollments_player_accepted_at": (["player_id", "accepted_at"], False, None),
        "uq_enrollments_held_activity_player": (
            ["activity_id", "player_id"], True, "(participation_state = 'holding_place'::text)",
        ),
    }),
], ids=["payment_methods", "enrollments"])
def test_schema_types_restrictions_and_indexes(migrated_database, table, columns, foreign_keys, indexes) -> None:
    with migrated_database.connect() as connection:
        inspector = inspect(connection)
        reflected = inspector.get_columns(table.name)
        assert [
            (col["name"], col["type"].compile(connection.dialect), col["nullable"]) for col in reflected
        ] == columns
        assert [(col.name, col.type.compile(connection.dialect), col.nullable) for col in table.columns] == columns
        assert all(col["default"] is None for col in reflected)
        assert inspector.get_pk_constraint(table.name)["constrained_columns"] == ["id"]
        keys = inspector.get_foreign_keys(table.name)
        assert all(key["options"] == {"ondelete": "RESTRICT"} for key in keys)
        assert {
            tuple(key["constrained_columns"]): (key["referred_table"], tuple(key["referred_columns"])) for key in keys
        } == foreign_keys
        assert {
            index["name"]: (
                index["column_names"], index["unique"], index.get("dialect_options", {}).get("postgresql_where"),
            ) for index in inspector.get_indexes(table.name) if not index.get("duplicates_constraint")
        } == indexes
        if table is METHODS:
            assert {tuple(key["column_names"]) for key in inspector.get_unique_constraints(table.name)} == {
                ("provider_reference",), ("id", "player_id"),
            }


def assert_violation(error: IntegrityError, sqlstate: str, constraint: str) -> None:
    assert error.orig.sqlstate == sqlstate
    assert error.orig.diag.constraint_name == constraint


def test_provider_reference_is_opaque_and_unique_across_players(migrated_database: Engine, seed_data: SeedData) -> None:
    first, second, _ = seed_data.players
    reference = "fixture-ref:å/slash:+%"
    with migrated_database.begin() as connection:
        connection.execute(METHODS.insert(), method_values(first) | {"provider_reference": reference})
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(METHODS.insert(), method_values(second) | {"provider_reference": reference})
        assert_violation(error.value, "23505", "uq_payment_methods_provider_reference")
        assert connection.scalar(select(METHODS.c.provider_reference).where(
            METHODS.c.provider_reference == reference,
        )) == reference


def test_enrollment_rejects_another_players_method(migrated_database: Engine, seed_data: SeedData) -> None:
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ENROLLMENTS.insert(), enrollment_values(seed_data, payment_method_id=seed_data.methods[1]))
    assert_violation(error.value, "23503", "fk_enrollments_payment_method_owner")


@pytest.mark.parametrize("state,ended_at,constraint", [
    ("confirmed", ACCEPTED, "ck_enrollments_participation_state"),
    ("holding_place", ACCEPTED, "ck_enrollments_participation_timestamps"),
    *[(state, None, "ck_enrollments_participation_timestamps") for state in TERMINAL_STATES],
    *[(state, ACCEPTED - timedelta(microseconds=1), "ck_enrollments_participation_timestamps")
      for state in TERMINAL_STATES],
])
def test_invalid_participation_shape(migrated_database, seed_data, state, ended_at, constraint) -> None:
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ENROLLMENTS.insert(), enrollment_values(seed_data, participation_state=state, ended_at=ended_at))
    assert_violation(error.value, "23514", constraint)


def test_terminal_history_keeps_referenced_records(migrated_database: Engine, seed_data: SeedData) -> None:
    with migrated_database.begin() as connection:
        connection.execute(ENROLLMENTS.insert(), enrollment_values(
            seed_data, participation_state="cancelled_by_player", ended_at=ACCEPTED,
        ))
        for table, key, constraint in (
            (ACTIVITIES, seed_data.activities[0], "fk_enrollments_activity"),
            (METHODS, seed_data.methods[0], "fk_enrollments_payment_method_owner"),
            (User.__table__, seed_data.players[1], "fk_payment_methods_player"),
        ):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(delete(table).where(table.c.id == key))
            assert_violation(error.value, "23001", constraint)


def test_held_counts_scope_history_and_release(postgres_sessions: sessionmaker[Session], seed_data: SeedData) -> None:
    first, second, empty = seed_data.activities
    one = enrollment_values(seed_data)
    two = enrollment_values(seed_data, player=1)
    with postgres_sessions.begin() as session:
        def first_availability() -> ActivityAvailability:
            return read_activity_availability(session, [first], checked_at=BEFORE)[first]

        assert first_availability() == ActivityAvailability(0, 2, "available")
        session.execute(ENROLLMENTS.insert(), [
            *[enrollment_values(seed_data, participation_state=state, ended_at=ACCEPTED) for state in TERMINAL_STATES],
            one,
            enrollment_values(seed_data, activity=1),
            enrollment_values(seed_data, activity=1, player=1, participation_state="cancelled_by_player", ended_at=BEFORE),
        ])
        assert read_activity_availability(session, [first, second, empty, first, uuid4()], checked_at=BEFORE) == {
            first: ActivityAvailability(1, 1, "available"), second: ActivityAvailability(1, 1, "available"),
            empty: ActivityAvailability(0, 2, "available"),
        }
        with pytest.raises(IntegrityError) as error, session.begin_nested():
            session.execute(ENROLLMENTS.insert(), enrollment_values(seed_data))
        assert_violation(error.value, "23505", "uq_enrollments_held_activity_player")
        session.execute(ENROLLMENTS.insert(), two)
        assert first_availability() == ActivityAvailability(2, 0, "full")
        session.execute(update(ENROLLMENTS).where(ENROLLMENTS.c.id == one["id"]).values(
            participation_state="cancelled_by_player", ended_at=ACCEPTED + timedelta(minutes=15),
        ))
        assert first_availability() == ActivityAvailability(1, 1, "available")
        rejoined = enrollment_values(seed_data, accepted_at=ACCEPTED + timedelta(minutes=30))
        session.execute(ENROLLMENTS.insert(), rejoined)
        assert first_availability() == ActivityAvailability(2, 0, "full")
        assert session.scalar(select(ENROLLMENTS.c.participation_state).where(
            ENROLLMENTS.c.id == one["id"],
        )) == "cancelled_by_player"
        session.execute(ENROLLMENTS.insert(), enrollment_values(seed_data, player=2))
        assert first_availability() == ActivityAvailability(3, -1, "full")


def test_read_uses_one_snapshot_and_fresh_database_clock(
    migrated_database: Engine, postgres_sessions: sessionmaker[Session], seed_data: SeedData,
) -> None:
    first, second, third = seed_data.activities
    with postgres_sessions.begin() as session:
        transaction_start = session.scalar(select(func.transaction_timestamp()))
        new_start = func.greatest(func.statement_timestamp() + timedelta(days=1), DEADLINE + timedelta(days=2))
        session.execute(update(ACTIVITIES).where(ACTIVITIES.c.id == first).values(
            confirmation_state="payment_processing", enrollment_deadline_at=func.statement_timestamp(),
            starts_at=new_start, ends_at=new_start + timedelta(hours=1),
        ))
        session.execute(update(ACTIVITIES).where(ACTIVITIES.c.id == second).values(confirmation_state="cancelled"))
        unflushed = session.get_one(Activity, first)
        unflushed.confirmation_state = "confirmed"
        statements = []

        def capture(_conn, _cursor, statement, _params, _context, _executemany):
            statements.append(statement)

        event.listen(migrated_database, "before_cursor_execute", capture)
        try:
            assert read_activity_availability(session, []) == {}
            values = read_availability_facts(session, [first, second, third])
        finally:
            event.remove(migrated_database, "before_cursor_execute", capture)
        assert len(statements) == 1
        checked_at, = {value.checked_at for value in values}
        assert checked_at > transaction_start
        assert {value.activity_id: value.confirmation_state for value in values}[first] == "payment_processing"
        assert unflushed in session.dirty
        session.expire(unflushed)
        projected = read_activity_availability(session, [first, second])
        assert projected[first].enrollment_availability == "closed"
        assert projected[second].enrollment_availability == "cancelled"
        assert session.scalar(select(Activity.confirmation_state).where(Activity.id == first)) == "payment_processing"


@pytest.mark.parametrize("state,offset,count,expected", [
    ("pending", -1, 0, "available"), ("confirmed", -1, 1, "available"),
    ("pending", -1, 2, "full"), ("confirmed", -1, 2, "full"), ("payment_processing", -1, 2, "payment_processing"),
    ("pending", 0, 2, "closed"), ("payment_processing", 0, 2, "closed"), ("confirmed", 1, 2, "closed"),
    ("cancelled", 1, 2, "cancelled"),
])
def test_persisted_availability_precedence(postgres_sessions, seed_data, state, offset, count, expected) -> None:
    first = seed_data.activities[0]
    instant = (DEADLINE + timedelta(microseconds=offset)).astimezone(timezone(timedelta(hours=-5)))
    with postgres_sessions.begin() as session:
        session.execute(update(ACTIVITIES).where(ACTIVITIES.c.id == first).values(confirmation_state=state))
        for player in range(count):
            session.execute(ENROLLMENTS.insert(), enrollment_values(seed_data, player=player))
        assert read_activity_availability(session, [first], checked_at=instant)[first] == ActivityAvailability(
            count, 2 - count, expected,
        )
    with postgres_sessions() as session:
        assert session.get_one(Activity, first).confirmation_state == state
        assert session.scalars(select(Enrollment.participation_state)).all() == ["holding_place"] * count


def test_caller_rollback_restores_existing_count(postgres_sessions: sessionmaker[Session], seed_data: SeedData) -> None:
    first = seed_data.activities[0]
    previous = enrollment_values(seed_data)
    with postgres_sessions.begin() as session:
        session.execute(ENROLLMENTS.insert(), previous)
    fresh = enrollment_values(seed_data, player=1)
    with postgres_sessions() as writer, postgres_sessions() as reader:
        writer.execute(update(ENROLLMENTS).where(ENROLLMENTS.c.id == previous["id"]).values(
            participation_state="cancelled_by_player", ended_at=DEADLINE,
        ))
        writer.execute(ENROLLMENTS.insert(), fresh)
        writer.execute(ENROLLMENTS.insert(), enrollment_values(seed_data, player=2))
        assert read_activity_availability(writer, [first], checked_at=BEFORE)[first].participant_count == 2
        assert read_activity_availability(reader, [first], checked_at=BEFORE)[first].participant_count == 1
        writer.rollback()
        assert read_activity_availability(reader, [first], checked_at=BEFORE)[first].participant_count == 1
        assert reader.execute(select(Enrollment.id, Enrollment.participation_state)).one() == (
            previous["id"], "holding_place",
        )


def test_concurrent_duplicate_held_inserts_cannot_both_commit(
    postgres_sessions: sessionmaker[Session], seed_data: SeedData,
) -> None:
    ready = Barrier(2, timeout=5)

    def try_insert(record: dict) -> tuple[int, str]:
        try:
            with postgres_sessions.begin() as session:
                session.connection().exec_driver_sql("SET LOCAL statement_timeout = '5s'")
                pid = session.scalar(select(func.pg_backend_pid()))
                ready.wait()
                session.execute(ENROLLMENTS.insert(), record)
        except IntegrityError as error:
            assert_violation(error, "23505", "uq_enrollments_held_activity_player")
            return pid, "duplicate"
        return pid, "committed"

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(try_insert, enrollment_values(seed_data)) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]
    assert len({pid for pid, _ in results}) == 2
    assert sorted(result for _, result in results) == ["committed", "duplicate"]
    with postgres_sessions() as session:
        assert session.scalar(select(func.count()).select_from(ENROLLMENTS)) == 1
