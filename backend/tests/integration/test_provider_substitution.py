from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.data_access.models import Payment, PaymentAttempt, PaymentMethod, SimProviderOperation
from app.enrollment.charge_dispatch import EnrollmentChargeDispatch
from app.enrollment.recovery import EnrollmentRecovery
from app.enrollment.service import EnrollmentAdmission, EnrollmentCancellation, EnrollmentStatus
from app.integrations.payment_provider import (
    AdjustmentRequest, AdjustmentResult, ChargeRequest, ChargeResult, IPaymentProvider, PaymentProviderUnavailable,
)
from app.modules.payment import Payment as PaymentService

from .test_enrollment_admission import Join, actors, publish


pytestmark = pytest.mark.postgres


class MemoryProvider:
    """Test implementation with opaque references and process-local replay storage."""

    def __init__(self) -> None:
        self.decline: set[str] = set()
        self.interrupt = False
        self.lose_response = False
        self.submissions: list[ChargeRequest] = []
        self.charges: dict[str, ChargeResult] = {}
        self.adjustments: dict[AdjustmentRequest, AdjustmentResult] = {}

    def register_method(self) -> str:
        return f"method-{uuid4()}"

    def submit_charge(self, request: ChargeRequest) -> ChargeResult:
        self.submissions.append(request)
        if self.interrupt:
            self.interrupt = False
            raise PaymentProviderUnavailable
        if request.operation_key not in self.charges:
            if request.method_reference in self.decline:
                result = ChargeResult("declined", datetime.now(UTC), request.operation_key)
            else:
                result = ChargeResult("succeeded", datetime.now(UTC), request.operation_key, f"receipt-{uuid4()}")
            self.charges[request.operation_key] = result
        if self.lose_response:
            self.lose_response = False
            raise PaymentProviderUnavailable
        return self.charges[request.operation_key]

    def resolve_or_suppress_charge(self, request: ChargeRequest) -> ChargeResult:
        return self.charges.setdefault(
            request.operation_key, ChargeResult("suppressed", datetime.now(UTC), request.operation_key),
        )

    def refund(self, request: AdjustmentRequest) -> AdjustmentResult:
        assert request.kind == "refund"
        return self._adjust(request)

    def reverse(self, request: AdjustmentRequest) -> AdjustmentResult:
        assert request.kind == "reversal"
        return self._adjust(request)

    def _adjust(self, request: AdjustmentRequest) -> AdjustmentResult:
        assert any(charge.provider_reference == request.target_charge_key for charge in self.charges.values())
        return self.adjustments.setdefault(
            request, AdjustmentResult(request.operation_key, f"adjustment-{uuid4()}", datetime.now(UTC)),
        )


def test_replace_provider_without_changing_enrollment_or_confirmation(migrated_database, postgres_sessions, actors):
    adapter = MemoryProvider()
    provider: IPaymentProvider = adapter
    payment = PaymentService(postgres_sessions, provider)
    recovery = EnrollmentRecovery(postgres_sessions, payment)
    dispatch = EnrollmentChargeDispatch(postgres_sessions, payment)
    admission = EnrollmentAdmission(postgres_sessions)
    cancellation = EnrollmentCancellation(postgres_sessions)
    status = EnrollmentStatus(postgres_sessions)

    def join(player, activity):
        registration = payment.register_method(player)
        member = Join(player, activity, uuid4(), registration.id)
        assert member.submit(admission).created
        return member

    def attempt_for(member):
        with postgres_sessions() as session:
            return session.scalars(select(PaymentAttempt.id).join(Payment).where(
                Payment.enrollment_id == member.identity,
            )).one()

    paid_activity = publish(migrated_database, actors.courts[0], minimum=1)
    paid = join(actors.players[0], paid_activity)
    adapter.lose_response = True
    with pytest.raises(PaymentProviderUnavailable):
        dispatch.dispatch(paid_activity, attempt_for(paid))
    original_request, = adapter.submissions
    original_result, = adapter.charges.values()
    waiting = status.get(paid.player, paid.identity)
    assert waiting.activity.confirmation_status == "payment_processing"
    assert waiting.payment.status == "processing"
    recovery.run_pass()
    assert adapter.submissions == [original_request, original_request]
    assert list(adapter.charges.values()) == [original_result]
    confirmed = status.get(paid.player, paid.identity)
    assert confirmed.activity.confirmation_status == "confirmed"
    assert confirmed.payment.status == "successful"
    cancellation.cancel(paid.player, paid.identity)
    recovery.run_pass()
    assert status.get(paid.player, paid.identity).payment.status == "refunded"

    interrupted = join(actors.players[1], paid_activity)
    attempt = attempt_for(interrupted)
    adapter.interrupt = True
    with pytest.raises(PaymentProviderUnavailable):
        dispatch.dispatch(paid_activity, attempt)
    cancellation.cancel(interrupted.player, interrupted.identity)
    recovery.run_pass()
    assert adapter.charges[f"charge:{attempt}"].outcome == "suppressed"
    assert status.get(interrupted.player, interrupted.identity).payment.status == "pending"

    failed_activity = publish(migrated_database, actors.courts[1], minimum=2)
    survivor = join(actors.players[0], failed_activity)
    failed = join(actors.players[1], failed_activity)
    with postgres_sessions() as session:
        adapter.decline.add(session.get_one(PaymentMethod, failed.method).provider_reference)
    recovery.run_pass()
    recovery.run_pass()
    assert status.get(survivor.player, survivor.identity).payment.status == "reversed"
    terminal = status.get(failed.player, failed.identity)
    assert terminal.payment.status == "failed"
    assert terminal.participation_status == "removed_for_payment_failure"
    assert terminal.activity.confirmation_status == "pending"
    assert sorted(result.outcome for result in adapter.charges.values()) == [
        "declined", "declined", "succeeded", "succeeded", "suppressed",
    ]
    assert sorted(request.kind for request in adapter.adjustments) == ["refund", "reversal"]
    before = len(adapter.charges), len(adapter.adjustments)
    recovery.run_pass()
    assert (len(adapter.charges), len(adapter.adjustments)) == before
    with postgres_sessions() as session:
        assert session.scalar(select(SimProviderOperation.operation_key).limit(1)) is None
