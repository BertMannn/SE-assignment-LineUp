from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from queue import Queue
from threading import Event
from time import monotonic
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, delete, func, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateTable

from app.activity.schedule import parse_copenhagen_wall_time
from app.data_access.models import Activity, Court, Venue


pytestmark = pytest.mark.postgres
ACTIVITIES = Activity.__table__
START = datetime(2026, 12, 8, 11, tzinfo=UTC)
HOUR = timedelta(hours=1)
EXCLUSION = "ex_activities_court_schedule"
RESERVING_STATES = ("pending", "payment_processing", "confirmed")


@pytest.fixture
def activity_courts(migrated_database: Engine) -> tuple[UUID, UUID]:
    venue_id, first, second = uuid4(), uuid4(), uuid4()
    with migrated_database.begin() as connection:
        connection.execute(Venue.__table__.insert(), {
            "id": venue_id, "name": "Sports hall", "location": "Odense",
        })
        connection.execute(Court.__table__.insert(), [
            {"id": first, "venue_id": venue_id, "label": "First", "kind": "court",
             "sport_type": "badminton", "participant_capacity": 2},
            {"id": second, "venue_id": venue_id, "label": "Second", "kind": "field",
             "sport_type": "football", "participant_capacity": 10},
        ])
    return first, second


def activity_values(
    court_id: UUID, start: datetime = START, end: datetime = START + HOUR,
) -> dict[str, object]:
    return {
        "id": uuid4(), "court_id": court_id, "sport": "doubles-tennis",
        "starts_at": start, "ends_at": end,
        "enrollment_deadline_at": START - 3 * HOUR, "cancellation_deadline_at": START - 3 * HOUR,
        "minimum_participants": 1, "maximum_participants": 4, "price_minor": 5000,
        "confirmation_state": "pending",
    }


def assert_violation(error: IntegrityError, sqlstate: str, constraint: str) -> None:
    assert error.orig.sqlstate == sqlstate
    assert error.orig.diag.constraint_name == constraint


def test_activity_columns_and_indexes_match_orm_metadata(migrated_database: Engine) -> None:
    with migrated_database.connect() as connection:
        inspector = inspect(connection)
        columns = inspector.get_columns("activities")
        assert [(column["name"], column["type"].compile(connection.dialect)) for column in columns] == [
            ("id", "UUID"), ("court_id", "UUID"), ("sport", "TEXT"),
            ("starts_at", "TIMESTAMP WITH TIME ZONE"), ("ends_at", "TIMESTAMP WITH TIME ZONE"),
            ("enrollment_deadline_at", "TIMESTAMP WITH TIME ZONE"),
            ("cancellation_deadline_at", "TIMESTAMP WITH TIME ZONE"),
            ("minimum_participants", "INTEGER"), ("maximum_participants", "INTEGER"),
            ("price_minor", "BIGINT"), ("confirmation_state", "TEXT"),
        ]
        assert [column["name"] for column in columns] == list(ACTIVITIES.columns.keys())
        assert all(not column["nullable"] and column["default"] is None for column in columns)
        assert inspector.get_pk_constraint("activities")["constrained_columns"] == ["id"]
        foreign_key, = inspector.get_foreign_keys("activities")
        assert foreign_key["constrained_columns"] == ["court_id"]
        assert foreign_key["referred_table"] == "courts"
        assert foreign_key["referred_columns"] == ["id"]
        assert foreign_key["options"] == {"ondelete": "RESTRICT"}

        indexes = {
            index["name"]: index for index in inspector.get_indexes("activities")
            if not index.get("duplicates_constraint")
        }
        assert set(indexes) == {index.name for index in ACTIVITIES.indexes} == {
            "ix_activities_sport_starts_at", "ix_activities_unconfirmed_enrollment_deadline",
        }
        assert indexes["ix_activities_sport_starts_at"]["column_names"] == ["sport", "starts_at"]
        partial = indexes["ix_activities_unconfirmed_enrollment_deadline"]
        assert partial["column_names"] == ["enrollment_deadline_at"]
        assert partial["dialect_options"]["postgresql_where"] == (
            "(confirmation_state = ANY (ARRAY['pending'::text, 'payment_processing'::text]))"
        )


def test_court_exclusion_matches_orm_metadata(migrated_database: Engine) -> None:
    with migrated_database.connect() as connection:
        definition, operator_class, extension = connection.exec_driver_sql(
            """
            SELECT pg_get_constraintdef(con.oid), opc.opcname, ext.extname
            FROM pg_constraint AS con
            JOIN pg_index AS idx ON idx.indexrelid = con.conindid
            JOIN pg_opclass AS opc ON opc.oid = idx.indclass[0]
            JOIN pg_depend AS dep ON dep.classid = 'pg_opclass'::regclass
                AND dep.objid = opc.oid AND dep.refclassid = 'pg_extension'::regclass
                AND dep.deptype = 'e'
            JOIN pg_extension AS ext ON ext.oid = dep.refobjid
            WHERE con.conrelid = 'activities'::regclass AND con.conname = %s AND con.contype = 'x'
            """,
            (EXCLUSION,),
        ).one()
        assert (operator_class, extension) == ("gist_uuid_ops", "btree_gist")
        assert definition == (
            "EXCLUDE USING gist (court_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) "
            "WHERE ((confirmation_state <> 'cancelled'::text))"
        )
        model_ddl = str(CreateTable(ACTIVITIES).compile(dialect=connection.dialect))
        assert (
            f"CONSTRAINT {EXCLUSION} EXCLUDE USING gist "
            "(court_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&) "
            "WHERE (confirmation_state <> 'cancelled')"
        ) in model_ddl


@pytest.mark.parametrize("column", list(ACTIVITIES.columns.keys()))
def test_activity_columns_are_required(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID], column: str,
) -> None:
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), activity_values(activity_courts[0]) | {column: None})
    assert error.value.orig.sqlstate == "23502"
    assert error.value.orig.diag.column_name == column


def test_activity_requires_an_existing_court(migrated_database: Engine) -> None:
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), activity_values(uuid4()))
    assert_violation(error.value, "23503", "fk_activities_court")


def test_even_cancelled_activities_restrict_court_deletion(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID],
) -> None:
    court_id = activity_courts[0]
    with migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), activity_values(court_id) | {"confirmation_state": "cancelled"})
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(delete(Court).where(Court.id == court_id))
        assert_violation(error.value, "23001", "fk_activities_court")


@pytest.mark.parametrize(
    "values,constraint",
    [
        ({"minimum_participants": 0}, "ck_activities_positive_minimum"),
        ({"minimum_participants": -1}, "ck_activities_positive_minimum"),
        ({"minimum_participants": 0, "maximum_participants": 0}, "ck_activities_positive_maximum"),
        ({"minimum_participants": -1, "maximum_participants": -1}, "ck_activities_positive_maximum"),
        ({"minimum_participants": 5}, "ck_activities_participant_limits"),
        ({"ends_at": START}, "ck_activities_start_before_end"),
        ({"ends_at": START - HOUR}, "ck_activities_start_before_end"),
        ({"enrollment_deadline_at": START + HOUR}, "ck_activities_enrollment_deadline"),
        ({"cancellation_deadline_at": START + HOUR}, "ck_activities_cancellation_deadline"),
        ({"price_minor": -1}, "ck_activities_nonnegative_price"),
        ({"confirmation_state": "available"}, "ck_activities_confirmation_state"),
    ],
)
def test_database_rejects_invalid_activity_fields(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID],
    values: dict[str, object], constraint: str,
) -> None:
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), activity_values(activity_courts[0]) | values)
    assert_violation(error.value, "23514", constraint)


def test_orm_round_trip_preserves_fold_instants_and_deadline_equality(
    activity_courts: tuple[UUID, UUID], postgres_sessions: sessionmaker[Session],
) -> None:
    first = parse_copenhagen_wall_time("2026-10-25T02:30:00+02:00")
    second = parse_copenhagen_wall_time("2026-10-25T02:30:00+01:00")
    values = activity_values(activity_courts[0], first, second) | {
        "enrollment_deadline_at": first, "cancellation_deadline_at": first - HOUR,
        "price_minor": 2**53 - 1,
    }
    with postgres_sessions.begin() as session:
        session.add(Activity(**values))
    with postgres_sessions() as session:
        saved = session.get_one(Activity, values["id"])
        assert saved.starts_at == saved.enrollment_deadline_at == first
        assert saved.ends_at == second
        assert saved.ends_at - saved.starts_at == HOUR
        assert saved.cancellation_deadline_at < saved.enrollment_deadline_at
        assert saved.price_minor == 2**53 - 1
        assert saved.maximum_participants == 4
        assert saved.sport == "doubles-tennis"


@pytest.mark.parametrize(
    "start,end",
    [(START + HOUR / 2, START + 2 * HOUR), (START, START + HOUR),
     (START + HOUR / 4, START + HOUR / 2)],
    ids=["intersecting", "identical", "contained"],
)
def test_same_court_rejects_overlaps(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID], start: datetime, end: datetime,
) -> None:
    court_id = activity_courts[0]
    with migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), activity_values(court_id))
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(ACTIVITIES.insert(), activity_values(court_id, start, end))
        assert_violation(error.value, "23P01", EXCLUSION)


@pytest.mark.parametrize("state", RESERVING_STATES)
def test_every_non_cancelled_state_reserves_a_slot(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID], state: str,
) -> None:
    court_id = activity_courts[0]
    with migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), activity_values(court_id) | {"confirmation_state": state})
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(ACTIVITIES.insert(), activity_values(court_id))
        assert_violation(error.value, "23P01", EXCLUSION)


def test_adjacency_and_overlaps_on_other_courts_are_allowed(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID],
) -> None:
    first, second = activity_courts
    with migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), [
            activity_values(first),
            activity_values(first, START + HOUR, START + 2 * HOUR),
            activity_values(first, START - HOUR, START),
            activity_values(second),
        ])
        assert connection.scalar(select(func.count()).select_from(ACTIVITIES)) == 4


def test_cancellation_releases_the_slot_and_reactivation_cannot_bypass_exclusion(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID],
) -> None:
    court_id = activity_courts[0]
    original = activity_values(court_id)
    original_update = update(ACTIVITIES).where(ACTIVITIES.c.id == original["id"])
    with migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), original | {"confirmation_state": "confirmed"})
        connection.execute(ACTIVITIES.insert(), activity_values(court_id) | {"confirmation_state": "cancelled"})
        connection.execute(original_update.values(confirmation_state="cancelled"))
        connection.execute(ACTIVITIES.insert(), activity_values(court_id))
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(original_update.values(confirmation_state="payment_processing"))
        assert_violation(error.value, "23P01", EXCLUSION)


@pytest.mark.parametrize("change", ["start", "end", "court"])
def test_updates_cannot_move_a_reserved_activity_into_another_slot(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID], change: str,
) -> None:
    first, second = activity_courts
    left = activity_values(first)
    right = activity_values(first, START + HOUR, START + 2 * HOUR)
    other_court = activity_values(second)
    activity_to_change, changes = {
        "start": (right, {"starts_at": START + HOUR / 2}),
        "end": (left, {"ends_at": START + HOUR + HOUR / 2}),
        "court": (other_court, {"court_id": first}),
    }[change]
    with migrated_database.begin() as connection:
        connection.execute(ACTIVITIES.insert(), [left, right, other_court])
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(update(ACTIVITIES).where(
                ACTIVITIES.c.id == activity_to_change["id"]
            ).values(**changes))
        assert_violation(error.value, "23P01", EXCLUSION)


def wait_for_blocked_insert(first: Connection, first_pid: int, second_pid: int) -> None:
    deadline = monotonic() + 5
    poll = Event()
    while monotonic() < deadline:
        blockers = first.exec_driver_sql("SELECT pg_blocking_pids(%s)", (second_pid,)).scalar_one()
        if first_pid in blockers:
            return
        poll.wait(0.01)
    pytest.fail("PostgreSQL did not report the second insert waiting for the first transaction")


@pytest.mark.parametrize("first_commits", [True, False], ids=["commit", "rollback"])
def test_concurrent_overlapping_inserts_resolve_after_the_first_transaction(
    migrated_database: Engine, activity_courts: tuple[UUID, UUID], first_commits: bool,
) -> None:
    court_id = activity_courts[0]
    first_activity = activity_values(court_id)
    second_activity = activity_values(court_id, START + HOUR / 2, START + 2 * HOUR)
    second_activity["confirmation_state"] = "confirmed"
    second_pid_ready: Queue[int] = Queue(maxsize=1)

    def insert_overlapping_activity() -> None:
        with migrated_database.begin() as second:
            second.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            second_pid_ready.put(second.exec_driver_sql("SELECT pg_backend_pid()").scalar_one())
            second.execute(ACTIVITIES.insert(), second_activity)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with migrated_database.connect() as first, first.begin() as reservation:
            first_pid = first.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            first.execute(ACTIVITIES.insert(), first_activity)
            outcome = executor.submit(insert_overlapping_activity)
            second_pid = second_pid_ready.get(timeout=5)
            assert second_pid != first_pid
            wait_for_blocked_insert(first, first_pid, second_pid)
            if not first_commits:
                reservation.rollback()
        if first_commits:
            with pytest.raises(IntegrityError) as error:
                outcome.result(timeout=5)
            assert_violation(error.value, "23P01", EXCLUSION)
        else:
            outcome.result(timeout=5)

    winner = first_activity if first_commits else second_activity
    with migrated_database.connect() as connection:
        assert connection.scalars(select(ACTIVITIES.c.id)).all() == [winner["id"]]
