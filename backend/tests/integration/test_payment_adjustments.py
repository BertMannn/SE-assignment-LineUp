from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import delete, event, inspect, select
from sqlalchemy.exc import IntegrityError

from app.data_access.models import Base, PaymentAdjustment
from app.integrations.payment_provider import (
    AdjustmentRejected, AdjustmentRequest, ChargeRequest, OperationPayloadConflict, PaymentProviderUnavailable,
    SimulatedPaymentProvider,
)

from .test_availability_data import assert_violation
from .test_confirmation_cohort_schema import (
    ATTEMPTS, CREATED, DISPATCHED, PAYMENTS, RESOLVED, RUNS,
    attempt_values, payment_values, run_values, seed_enrollment,
)
from .test_enrollment_admission import wait_for_blocked_request
from .test_sim_provider_ledger import OPERATIONS, ledger_rows, operation_values


pytestmark = pytest.mark.postgres
ADJUSTMENTS = PaymentAdjustment.__table__


def seed_charge_history(connection):
    enrollment = seed_enrollment(connection)
    run = run_values(enrollment["activity_id"])
    payment = payment_values(enrollment["id"], run["id"], state="succeeded")
    attempt = attempt_values(
        payment["id"], state="succeeded", dispatch_started_at=DISPATCHED, resolved_at=RESOLVED,
    )
    operation = operation_values(operation_key=f"charge:{attempt['id']}", amount_minor=payment["amount_minor"])
    attempt["provider_reference"] = operation["operation_key"]
    for table, row in ((RUNS, run), (PAYMENTS, payment), (ATTEMPTS, attempt), (OPERATIONS, operation)):
        connection.execute(table.insert(), row)
    return attempt["id"]


def adjustment_values(attempt_id, **changes):
    return {
        "id": uuid4(), "charge_attempt_id": attempt_id, "kind": "reversal", "state": "requested",
        "requested_at": RESOLVED,
    } | changes


def test_adjustment_migration_round_trip_preserves_domain_and_provider_history(postgres_engine, alembic_config):
    previous_revision = "0005_sim_provider_ledger"
    revision = "0006_payment_adjustments"
    with postgres_engine.connect() as connection, connection.begin() as transaction:
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, previous_revision)
        attempt_id = seed_charge_history(connection)
        original = {
            table: connection.execute(select(table).order_by(*table.primary_key.columns)).all()
            for table in Base.metadata.sorted_tables if table.name in inspect(connection).get_table_names()
        }
        schema = set(inspect(connection).get_table_names())
        command.upgrade(alembic_config, revision)
        connection.execute(ADJUSTMENTS.insert(), adjustment_values(attempt_id))
        for operation, target, expected in (
            (command.downgrade, previous_revision, schema),
            (command.upgrade, revision, schema | {ADJUSTMENTS.name}),
        ):
            operation(alembic_config, target)
            assert set(inspect(connection).get_table_names()) == expected
            for table, rows in original.items():
                assert connection.execute(select(table).order_by(*table.primary_key.columns)).all() == rows
        assert connection.execute(select(ADJUSTMENTS)).all() == []
        transaction.rollback()


@pytest.fixture
def successful_attempt(migrated_database):
    with migrated_database.begin() as connection:
        return seed_charge_history(connection)


@pytest.mark.parametrize(("changes", "constraint"), [
    ({"kind": "charge"}, "ck_payment_adjustments_kind"),
    ({"state": "invalid"}, "ck_payment_adjustments_state"),
    ({"state": "succeeded", "completed_at": RESOLVED}, "ck_payment_adjustments_completion"),
    ({"state": "succeeded", "completed_at": CREATED, "provider_reference": "provider-fixture"},
     "ck_payment_adjustments_completion"),
    ({"state": "resolving", "completed_at": RESOLVED}, "ck_payment_adjustments_completion"),
    ({"state": "resolving", "last_error_code": "provider_rejected"}, "ck_payment_adjustments_error_code"),
    ({"state": "needs_attention"}, "ck_payment_adjustments_error_code"),
    ({"state": "needs_attention", "last_error_code": "Private provider detail"}, "ck_payment_adjustments_error_code"),
])
def test_adjustment_lifecycle_constraints(migrated_database, successful_attempt, changes, constraint):
    with pytest.raises(IntegrityError) as error, migrated_database.begin() as connection:
        connection.execute(ADJUSTMENTS.insert(), adjustment_values(successful_attempt, **changes))
    assert_violation(error.value, "23514", constraint)


def test_adjustment_has_one_restrictive_historical_relationship(migrated_database, successful_attempt):
    with migrated_database.begin() as connection:
        connection.execute(ADJUSTMENTS.insert(), adjustment_values(successful_attempt))
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(ADJUSTMENTS.insert(), adjustment_values(successful_attempt, kind="refund"))
        assert_violation(error.value, "23505", "uq_payment_adjustments_charge_attempt")
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(delete(ATTEMPTS).where(ATTEMPTS.c.id == successful_attempt))
        assert_violation(error.value, "23001", "fk_payment_adjustments_charge_attempt")


def adjustment_request(kind, charge, amount):
    return AdjustmentRequest(kind, f"{kind}:{uuid4()}", charge.operation_key, amount)


def adjustment_operation(provider, kind):
    return provider.refund if kind == "refund" else provider.reverse


@pytest.mark.parametrize("kind", ["refund", "reversal"])
@pytest.mark.parametrize("amount", [0, 5_000_000_000])
def test_provider_adjusts_full_amount_once_and_replays_in_a_fresh_instance(
    migrated_database, postgres_sessions, kind, amount,
):
    provider = SimulatedPaymentProvider(postgres_sessions)
    charge = provider.submit_charge(ChargeRequest(f"charge:{uuid4()}", amount, "fixture-method"))
    request = adjustment_request(kind, charge, amount)
    result = adjustment_operation(provider, kind)(request)
    restarted = SimulatedPaymentProvider(postgres_sessions, allow_adjustment=lambda _request: False)
    assert adjustment_operation(restarted, kind)(request) == result
    before = ledger_rows(migrated_database)
    with pytest.raises(OperationPayloadConflict):
        adjustment_operation(restarted, kind)(replace(request, amount_minor=amount + 1))
    other_kind = "refund" if kind == "reversal" else "reversal"
    with pytest.raises(AdjustmentRejected, match="^already_adjusted$"):
        adjustment_operation(SimulatedPaymentProvider(postgres_sessions), other_kind)(
            adjustment_request(other_kind, charge, amount),
        )
    assert ledger_rows(migrated_database) == before
    adjustment, = [row for row in before if row.kind == kind]
    assert (adjustment.operation_key, adjustment.target_charge_key, adjustment.amount_minor) == (
        result.provider_reference, charge.operation_key, amount,
    )


@pytest.mark.parametrize("target", ["missing", "declined", "suppressed", "wrong_amount", "adjustment"])
def test_provider_validates_original_successful_charge_and_exact_amount(migrated_database, postgres_sessions, target):
    charge_request = ChargeRequest(f"charge:{uuid4()}", 10, "fixture-method")
    provider = SimulatedPaymentProvider(postgres_sessions, decide_charge=lambda _request: "declined")
    target_key = charge_request.operation_key
    if target == "declined":
        provider.submit_charge(charge_request)
    elif target == "suppressed":
        provider.resolve_or_suppress_charge(charge_request)
    elif target in {"wrong_amount", "adjustment"}:
        provider = SimulatedPaymentProvider(postgres_sessions)
        charge = provider.submit_charge(charge_request)
        if target == "adjustment":
            target_key = provider.refund(adjustment_request("refund", charge, 10)).operation_key
    request = AdjustmentRequest("reversal", f"reversal:{uuid4()}", target_key, 9 if target == "wrong_amount" else 10)
    before = ledger_rows(migrated_database)
    with pytest.raises(AdjustmentRejected, match="^invalid_target$"):
        provider.reverse(request)
    assert ledger_rows(migrated_database) == before


@pytest.mark.parametrize("contender", ["duplicate", "other_key", "different_payload"])
def test_provider_arbitrates_concurrent_adjustments(migrated_database, postgres_sessions, contender):
    provider = SimulatedPaymentProvider(postgres_sessions)
    charge = provider.submit_charge(ChargeRequest(f"charge:{uuid4()}", 1250, "fixture-method"))
    request = adjustment_request("reversal", charge, 1250)
    other = request
    if contender == "other_key":
        other = adjustment_request("refund", charge, 1250)
    elif contender == "different_payload":
        other_charge = provider.submit_charge(ChargeRequest(f"charge:{uuid4()}", 1250, "other-fixture"))
        other = replace(request, target_charge_key=other_charge.operation_key)
    inserted, release = Event(), Event()
    blocker_pid = []

    def hold_first_insert(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO sim_provider_operations") and not inserted.is_set():
            blocker_pid.append(connection.connection.driver_connection.info.backend_pid)
            inserted.set()
            assert release.wait(12), "Test did not release first provider adjustment"

    event.listen(migrated_database, "after_cursor_execute", hold_first_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner = pool.submit(provider.reverse, request)
            try:
                assert inserted.wait(8)
                fresh = SimulatedPaymentProvider(postgres_sessions)
                waiting = pool.submit(adjustment_operation(fresh, other.kind), other)
                with migrated_database.connect() as observer:
                    wait_for_blocked_request(observer, blocker_pid[0])
            finally:
                release.set()
            first = winner.result(timeout=10)
            if contender == "duplicate":
                assert waiting.result(timeout=10) == first
            else:
                error = AdjustmentRejected if contender == "other_key" else OperationPayloadConflict
                with pytest.raises(error):
                    waiting.result(timeout=10)
    finally:
        event.remove(migrated_database, "after_cursor_execute", hold_first_insert)
    adjustment, = [row for row in ledger_rows(migrated_database) if row.kind != "charge"]
    assert (adjustment.operation_key, adjustment.target_charge_key) == (request.operation_key, charge.operation_key)


def test_interrupted_provider_transaction_does_not_apply_adjustment(migrated_database, postgres_sessions):
    provider = SimulatedPaymentProvider(postgres_sessions)
    charge = provider.submit_charge(ChargeRequest(f"charge:{uuid4()}", 1250, "fixture-method"))
    request = adjustment_request("reversal", charge, 1250)

    def abort_after_insert(connection, cursor, statement, params, context, executemany):
        if statement.startswith("INSERT INTO sim_provider_operations"):
            cursor.execute("DO $$ BEGIN RAISE EXCEPTION 'fixture database diagnostics'; END $$")

    event.listen(migrated_database, "after_cursor_execute", abort_after_insert)
    try:
        with pytest.raises(PaymentProviderUnavailable, match="^Adjustment outcome is unknown$"):
            provider.reverse(request)
    finally:
        event.remove(migrated_database, "after_cursor_execute", abort_after_insert)
    assert [row.kind for row in ledger_rows(migrated_database)] == ["charge"]
    assert provider.reverse(request).operation_key == request.operation_key
