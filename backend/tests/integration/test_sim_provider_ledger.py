from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import delete, event, inspect, select
from sqlalchemy.exc import IntegrityError

from app.data_access.models import Base, SimProviderOperation
from app.integrations.payment_provider import (
    ChargeRequest, OperationPayloadConflict, PaymentProviderUnavailable, SimulatedPaymentProvider,
)

from .test_availability_data import assert_violation
from .test_confirmation_cohort_schema import (
    ATTEMPTS, PAYMENTS, RUNS, attempt_values, payment_values, run_values, seed_enrollment,
)
from .test_enrollment_admission import wait_for_blocked_request


pytestmark = pytest.mark.postgres
OPERATIONS = SimProviderOperation.__table__


def ledger_rows(engine):
    with engine.connect() as connection:
        return connection.execute(select(OPERATIONS).order_by(OPERATIONS.c.operation_key)).all()


def operation_values(**changes):
    return {
        "operation_key": f"charge:{uuid4()}", "kind": "charge", "amount_minor": 1250,
        "method_reference": "fixture-method", "target_charge_key": None,
        "outcome": "succeeded", "decided_at": datetime(2099, 1, 1, tzinfo=UTC),
    } | changes


@pytest.fixture
def charge_request():
    return ChargeRequest(f"charge:{uuid4()}", 1250, "private-fixture-method")


def test_ledger_revision_round_trip_preserves_domain_history(postgres_engine, alembic_config):
    revision = "0004_confirmation_cohort"
    ledger_revision = "0005_sim_provider_ledger"
    with postgres_engine.connect() as connection, connection.begin() as transaction:
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, revision)
        enrollment = seed_enrollment(connection)
        run = run_values(enrollment["activity_id"])
        payment = payment_values(enrollment["id"], run["id"])
        connection.execute(RUNS.insert(), run)
        connection.execute(PAYMENTS.insert(), payment)
        connection.execute(ATTEMPTS.insert(), attempt_values(payment["id"]))
        original = {
            table: connection.execute(select(table).order_by(table.c.id)).all()
            for table in Base.metadata.sorted_tables if table.name not in {OPERATIONS.name, "payment_adjustments"}
        }
        domain_schema = set(inspect(connection).get_table_names())
        command.upgrade(alembic_config, ledger_revision)
        connection.execute(OPERATIONS.insert(), operation_values())
        foreign_keys = inspect(connection).get_foreign_keys(OPERATIONS.name)
        assert [(key["referred_table"], key["options"]) for key in foreign_keys] == [
            (OPERATIONS.name, {"ondelete": "RESTRICT"}),
        ]

        for operation, target, expected in (
            (command.downgrade, revision, domain_schema),
            (command.upgrade, ledger_revision, domain_schema | {OPERATIONS.name}),
        ):
            operation(alembic_config, target)
            assert set(inspect(connection).get_table_names()) == expected
            for table, rows in original.items():
                assert connection.execute(select(table).order_by(table.c.id)).all() == rows
        assert connection.execute(select(OPERATIONS)).all() == []
        transaction.rollback()


@pytest.mark.parametrize(("changes", "constraint"), [
    ({"kind": "adjustment"}, "ck_sim_provider_operations_kind"),
    ({"amount_minor": -1}, "ck_sim_provider_operations_amount"),
    ({"method_reference": None}, "ck_sim_provider_operations_payload"),
    ({"target_charge_key": "unused"}, "ck_sim_provider_operations_payload"),
    ({"kind": "refund", "method_reference": None}, "ck_sim_provider_operations_payload"),
    ({"kind": "refund", "target_charge_key": "unused"}, "ck_sim_provider_operations_payload"),
    ({"outcome": "unknown"}, "ck_sim_provider_operations_outcome"),
    ({"kind": "refund", "method_reference": None, "target_charge_key": "unused", "outcome": "declined"},
     "ck_sim_provider_operations_outcome"),
    ({"kind": "reversal", "method_reference": None, "target_charge_key": "unused", "outcome": "suppressed"},
     "ck_sim_provider_operations_outcome"),
])
def test_ledger_rejects_invalid_record_shapes(migrated_database, changes, constraint):
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(OPERATIONS.insert(), operation_values(**changes))
    assert_violation(error.value, "23514", constraint)


def test_schema_reserves_one_successful_adjustment_per_exact_charge(migrated_database):
    charge = operation_values(amount_minor=0)
    adjustment = operation_values(
        operation_key=f"refund:{uuid4()}", kind="refund", method_reference=None,
        target_charge_key=charge["operation_key"], amount_minor=0,
    )
    with migrated_database.begin() as connection:
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(OPERATIONS.insert(), adjustment)
        assert_violation(error.value, "23503", "fk_sim_provider_operations_target")

        connection.execute(OPERATIONS.insert(), charge)
        connection.execute(OPERATIONS.insert(), adjustment)
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(OPERATIONS.insert(), adjustment | {"operation_key": f"reversal:{uuid4()}", "kind": "reversal"})
        assert_violation(error.value, "23505", "uq_sim_provider_operations_successful_adjustment")

        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(delete(OPERATIONS).where(OPERATIONS.c.operation_key == charge["operation_key"]))
        assert_violation(error.value, "23001", "fk_sim_provider_operations_target")


@pytest.mark.parametrize("price", [0, 5_000_000_000])
def test_ten_deliveries_reuse_one_committed_charge(migrated_database, postgres_sessions, charge_request, price):
    request = replace(charge_request, amount_minor=price)
    original = SimulatedPaymentProvider(postgres_sessions).submit_charge(request)

    def no_new_decision(_request):
        pytest.fail("A committed charge was evaluated again")

    restarted = SimulatedPaymentProvider(postgres_sessions, decide_charge=no_new_decision)
    assert [restarted.submit_charge(request) for _ in range(9)] == [original] * 9
    row, = ledger_rows(migrated_database)
    assert (row.operation_key, row.kind, row.amount_minor, row.method_reference, row.target_charge_key) == (
        request.operation_key, "charge", price, request.method_reference, None,
    )
    assert row.outcome == original.outcome == "succeeded"
    assert row.decided_at == original.decided_at


@pytest.mark.parametrize("field,value", [("amount_minor", 0), ("method_reference", "other-fixture-method")])
def test_both_delivery_modes_reject_a_different_payload_without_changing_history(
    migrated_database, postgres_sessions, charge_request, field, value,
):
    provider = SimulatedPaymentProvider(postgres_sessions)
    initial = provider.submit_charge(charge_request)
    before = ledger_rows(migrated_database)
    changed = replace(charge_request, **{field: value})
    for deliver in (provider.submit_charge, provider.resolve_or_suppress_charge):
        with pytest.raises(OperationPayloadConflict, match="payload does not match"):
            deliver(changed)
    assert provider.submit_charge(charge_request) == initial
    assert ledger_rows(migrated_database) == before


def test_database_failure_before_commit_leaves_no_effect_and_decline_is_durable(
    migrated_database, postgres_sessions, charge_request,
):
    provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=lambda _request: "declined")

    def fail_after_uncommitted_effect(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO sim_provider_operations"):
            cursor.execute("DO $$ BEGIN RAISE EXCEPTION 'fixture database diagnostics'; END $$")

    event.listen(migrated_database, "after_cursor_execute", fail_after_uncommitted_effect)
    try:
        with pytest.raises(PaymentProviderUnavailable, match="^Charge outcome is unknown$"):
            provider.submit_charge(charge_request)
    finally:
        event.remove(migrated_database, "after_cursor_execute", fail_after_uncommitted_effect)
    assert ledger_rows(migrated_database) == []
    decline = provider.submit_charge(charge_request)
    assert decline.outcome == "declined"
    fresh = SimulatedPaymentProvider(postgres_sessions)
    assert fresh.submit_charge(charge_request) == fresh.resolve_or_suppress_charge(charge_request) == decline
    row, = ledger_rows(migrated_database)
    assert row.outcome == "declined"


@pytest.mark.parametrize(("first_mode", "second_mode", "expected"), [
    ("submit_charge", "submit_charge", "succeeded"),
    ("submit_charge", "resolve_or_suppress_charge", "succeeded"),
    ("resolve_or_suppress_charge", "submit_charge", "suppressed"),
    ("submit_charge", "conflicting_submission", "succeeded"),
])
def test_postgres_arbitrates_concurrent_operations(
    migrated_database, postgres_sessions, charge_request, first_mode, second_mode, expected,
):
    provider = SimulatedPaymentProvider(postgres_sessions)
    fresh_provider = SimulatedPaymentProvider(postgres_sessions)
    winning = getattr(provider, first_mode)
    conflicting = second_mode == "conflicting_submission"
    other_request = replace(charge_request, amount_minor=0) if conflicting else charge_request
    competing = fresh_provider.submit_charge if conflicting else getattr(fresh_provider, second_mode)
    inserted, release = Event(), Event()
    blocker_pid = []

    def hold_first_insert(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO sim_provider_operations") and not inserted.is_set():
            blocker_pid.append(connection.connection.driver_connection.info.backend_pid)
            inserted.set()
            assert release.wait(12), "Test did not release first provider operation"

    event.listen(migrated_database, "after_cursor_execute", hold_first_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner = pool.submit(winning, charge_request)
            try:
                assert inserted.wait(8)
                contender = pool.submit(competing, other_request)
                with migrated_database.connect() as observer:
                    wait_for_blocked_request(observer, blocker_pid[0])
                    assert observer.execute(select(OPERATIONS)).all() == []
            finally:
                release.set()
            outcome = winner.result(timeout=10)
            if conflicting:
                with pytest.raises(OperationPayloadConflict):
                    contender.result(timeout=10)
            else:
                assert contender.result(timeout=10) == outcome
    finally:
        event.remove(migrated_database, "after_cursor_execute", hold_first_insert)
    row, = ledger_rows(migrated_database)
    assert row.outcome == outcome.outcome == expected
    assert row.amount_minor == charge_request.amount_minor
    assert fresh_provider.resolve_or_suppress_charge(charge_request) == outcome
    assert fresh_provider.submit_charge(charge_request) == outcome
