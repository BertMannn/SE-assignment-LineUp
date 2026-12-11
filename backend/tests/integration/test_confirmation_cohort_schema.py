from datetime import timedelta
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import delete, inspect, select
from sqlalchemy.exc import IntegrityError

from app.data_access.models import Activity, ConfirmationRun, Court, Enrollment, Payment, PaymentAttempt, User, Venue

from .test_availability_data import (
    ACCEPTED, METHODS, SeedData, assert_violation, enrollment_values, method_values, seed_activity_data,
)


pytestmark = pytest.mark.postgres
RUNS, PAYMENTS, ATTEMPTS = (model.__table__ for model in (ConfirmationRun, Payment, PaymentAttempt))
ENROLLMENTS = Enrollment.__table__
CREATED = ACCEPTED + timedelta(minutes=1)
DISPATCHED = CREATED + timedelta(seconds=1)
RESOLVED = DISPATCHED + timedelta(seconds=1)


def seed_enrollment(connection):
    activities, players = seed_activity_data(connection)
    methods = tuple(method_values(player) for player in players)
    connection.execute(METHODS.insert(), methods)
    seed = SeedData(activities, players, tuple(method["id"] for method in methods))
    enrollment = enrollment_values(seed)
    connection.execute(ENROLLMENTS.insert(), enrollment)
    return enrollment


def run_values(activity_id, **changes):
    return {"id": uuid4(), "activity_id": activity_id, "state": "collecting", "started_at": CREATED} | changes


def payment_values(enrollment_id, run_id, **changes):
    return {
        "id": uuid4(), "enrollment_id": enrollment_id, "confirmation_run_id": run_id,
        "sequence_no": 1, "amount_minor": 5250, "state": "queued", "created_at": CREATED,
    } | changes


def attempt_values(payment_id, **changes):
    return {"id": uuid4(), "payment_id": payment_id, "attempt_no": 1, "state": "ready", "created_at": CREATED} | changes


def test_cohort_revision_round_trip_preserves_existing_domain_data(postgres_engine, alembic_config):
    previous_revision = "0003_availability_data"
    cohort_revision = "0004_confirmation_cohort"
    existing_tables = [model.__table__ for model in (Venue, Court, User, Activity, Enrollment)] + [METHODS]
    with postgres_engine.connect() as connection, connection.begin() as transaction:
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, previous_revision)
        enrollment = seed_enrollment(connection)
        original = {table: connection.execute(select(table).order_by(table.c.id)).all() for table in existing_tables}
        existing_names = set(inspect(connection).get_table_names())
        new_names = {RUNS.name, PAYMENTS.name, ATTEMPTS.name}

        command.upgrade(alembic_config, cohort_revision)
        assert set(inspect(connection).get_table_names()) == existing_names | new_names
        run = run_values(enrollment["activity_id"])
        payment = payment_values(enrollment["id"], run["id"])
        connection.execute(RUNS.insert(), run)
        connection.execute(PAYMENTS.insert(), payment)
        connection.execute(ATTEMPTS.insert(), attempt_values(payment["id"]))
        for operation, target, expected in (
            (command.downgrade, previous_revision, existing_names),
            (command.upgrade, cohort_revision, existing_names | new_names),
        ):
            operation(alembic_config, target)
            assert set(inspect(connection).get_table_names()) == expected
            for table, rows in original.items():
                assert connection.execute(select(table).order_by(table.c.id)).all() == rows
        assert all(connection.execute(select(table)).all() == [] for table in (RUNS, PAYMENTS, ATTEMPTS))
        transaction.rollback()


@pytest.fixture
def history(migrated_database):
    with migrated_database.begin() as connection:
        enrollment = seed_enrollment(connection)
        run = run_values(
            enrollment["activity_id"], state="unsuccessful", failure_reason="payment_failure", settled_at=RESOLVED,
        )
        payment = payment_values(enrollment["id"], run["id"], state="succeeded")
        attempt = attempt_values(
            payment["id"], state="succeeded", dispatch_started_at=DISPATCHED, resolved_at=RESOLVED,
        )
        for table, row in ((RUNS, run), (PAYMENTS, payment), (ATTEMPTS, attempt)):
            connection.execute(table.insert(), row)
    return enrollment, run, payment


@pytest.mark.parametrize(("changes", "constraint"), [
    ({"state": "confirmed"}, "ck_confirmation_runs_failure_reason"),
    ({"state": "compensating"}, "ck_confirmation_runs_failure_reason"),
    ({"state": "compensating", "failure_reason": "declined"}, "ck_confirmation_runs_failure_reason"),
    ({"failure_reason": "payment_failure"}, "ck_confirmation_runs_failure_reason"),
    ({"settled_at": CREATED}, "ck_confirmation_runs_settlement"),
    ({"state": "succeeded"}, "ck_confirmation_runs_settlement"),
    ({"state": "succeeded", "settled_at": ACCEPTED}, "ck_confirmation_runs_settlement"),
    ({"state": "unsuccessful", "failure_reason": "deadline_expired"}, "ck_confirmation_runs_settlement"),
])
def test_confirmation_run_rejects_invalid_lifecycle_shape(migrated_database, history, changes, constraint):
    enrollment, _, _ = history
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(RUNS.insert(), run_values(enrollment["activity_id"], **changes))
    assert_violation(error.value, "23514", constraint)


def test_only_one_unsettled_run_and_settled_history_is_retained(migrated_database, history):
    enrollment, old_run, _ = history
    activity_id = enrollment["activity_id"]
    collecting = run_values(activity_id)
    with migrated_database.begin() as connection:
        connection.execute(RUNS.insert(), collecting)
        for changes in ({}, {"state": "compensating", "failure_reason": "deadline_expired"}):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(RUNS.insert(), run_values(activity_id, **changes))
            assert_violation(error.value, "23505", "uq_confirmation_runs_unsettled_activity")
        connection.execute(RUNS.update().where(RUNS.c.id == collecting["id"]).values(
            state="compensating", failure_reason="deadline_expired",
        ))
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(RUNS.insert(), run_values(activity_id))
        assert_violation(error.value, "23505", "uq_confirmation_runs_unsettled_activity")
        assert set(connection.scalars(select(RUNS.c.id))) == {old_run["id"], collecting["id"]}


@pytest.mark.parametrize(("changes", "constraint"), [
    ({"state": "ready"}, "ck_payments_state"),
    ({"amount_minor": -1}, "ck_payments_nonnegative_amount"),
    ({"sequence_no": 0}, "ck_payments_positive_sequence"),
])
def test_payment_rejects_invalid_workflow_values(migrated_database, history, changes, constraint):
    enrollment, _, _ = history
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(PAYMENTS.insert(), payment_values(enrollment["id"], None, **changes))
    assert_violation(error.value, "23514", constraint)


def test_payment_uniqueness_distinguishes_run_membership_sequence_and_runless_payment(migrated_database, history):
    enrollment, old_run, _ = history
    with migrated_database.begin() as connection:
        new_run = run_values(enrollment["activity_id"])
        connection.execute(RUNS.insert(), new_run)
        for run_id, sequence_no, constraint in (
            (old_run["id"], 2, "uq_payments_run_enrollment"),
            (new_run["id"], 1, "uq_payments_enrollment_sequence"),
        ):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(PAYMENTS.insert(), payment_values(enrollment["id"], run_id, sequence_no=sequence_no))
            assert_violation(error.value, "23505", constraint)
        connection.execute(PAYMENTS.insert(), payment_values(enrollment["id"], new_run["id"], sequence_no=2))
        connection.execute(PAYMENTS.insert(), payment_values(enrollment["id"], None, sequence_no=3))
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(PAYMENTS.insert(), payment_values(enrollment["id"], None, sequence_no=4))
        assert_violation(error.value, "23505", "uq_payments_runless_enrollment")


@pytest.mark.parametrize(("changes", "constraint"), [
    ({"state": "queued"}, "ck_payment_attempts_lifecycle_timestamps"),
    ({"attempt_no": 0}, "ck_payment_attempts_number"),
    ({"attempt_no": 3}, "ck_payment_attempts_number"),
    ({"dispatch_started_at": DISPATCHED}, "ck_payment_attempts_lifecycle_timestamps"),
    ({"state": "in_flight"}, "ck_payment_attempts_lifecycle_timestamps"),
    ({"state": "in_flight", "dispatch_started_at": DISPATCHED, "resolved_at": RESOLVED},
     "ck_payment_attempts_lifecycle_timestamps"),
    ({"state": "succeeded", "resolved_at": RESOLVED}, "ck_payment_attempts_lifecycle_timestamps"),
    ({"state": "declined", "dispatch_started_at": DISPATCHED}, "ck_payment_attempts_lifecycle_timestamps"),
    ({"state": "suppressed"}, "ck_payment_attempts_lifecycle_timestamps"),
    ({"state": "in_flight", "dispatch_started_at": ACCEPTED}, "ck_payment_attempts_timestamp_order"),
    ({"state": "succeeded", "dispatch_started_at": DISPATCHED, "resolved_at": CREATED},
     "ck_payment_attempts_timestamp_order"),
    ({"state": "suppressed", "resolved_at": ACCEPTED}, "ck_payment_attempts_timestamp_order"),
])
def test_attempt_rejects_invalid_ordinals_and_lifecycle_times(migrated_database, history, changes, constraint):
    _, _, payment = history
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ATTEMPTS.insert(), attempt_values(payment["id"], **({"attempt_no": 2} | changes)))
    assert_violation(error.value, "23514", constraint)


def test_attempt_ordinal_and_success_are_unique(migrated_database, history):
    _, _, payment = history
    with migrated_database.begin() as connection:
        for changes, constraint in (
            ({}, "uq_payment_attempts_payment_number"),
            ({"attempt_no": 2, "state": "succeeded", "dispatch_started_at": DISPATCHED, "resolved_at": RESOLVED},
             "uq_payment_attempts_successful_payment"),
        ):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(ATTEMPTS.insert(), attempt_values(payment["id"], **changes))
            assert_violation(error.value, "23505", constraint)


@pytest.mark.parametrize("dispatch_started_at", [None, DISPATCHED])
def test_suppressed_attempt_can_record_either_dispatch_path(migrated_database, history, dispatch_started_at):
    enrollment, _, _ = history
    with migrated_database.begin() as connection:
        payment = payment_values(enrollment["id"], None, sequence_no=2, state="stopped")
        connection.execute(PAYMENTS.insert(), payment)
        connection.execute(ATTEMPTS.insert(), attempt_values(
            payment["id"], state="suppressed", dispatch_started_at=dispatch_started_at, resolved_at=RESOLVED,
        ))


def test_referenced_records_cannot_be_deleted_from_payment_history(migrated_database, history):
    enrollment, run, payment = history
    with migrated_database.begin() as connection:
        # A separate activity with only run history isolates the direct FK.
        activity_id = connection.scalars(
            select(Activity.id).where(Activity.id != enrollment["activity_id"]).limit(1),
        ).one()
        connection.execute(RUNS.insert(), run_values(activity_id))
        for table, record_id, constraint in (
            (Activity.__table__, activity_id, "fk_confirmation_runs_activity"),
            (ENROLLMENTS, enrollment["id"], "fk_payments_enrollment"),
            (RUNS, run["id"], "fk_payments_confirmation_run"),
            (PAYMENTS, payment["id"], "fk_payment_attempts_payment"),
        ):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(delete(table).where(table.c.id == record_id))
            assert_violation(error.value, "23001", constraint)
