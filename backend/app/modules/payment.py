from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy.orm import Session, sessionmaker

from app.data_access.accounts import find_current_account
from app.data_access.adjustments import CompensationCharge, add_adjustments
from app.data_access.models import Payment as PaymentRecord
from app.data_access.models import PaymentAdjustment, PaymentAttempt
from app.data_access.payment_methods import insert_payment_method, list_payment_methods, lock_owned_method
from app.data_access.payments import (
    ChargeContext, add_charge_workflows, add_payment_attempt, read_latest_payment_sequences,
)
from app.integrations.payment_provider import (
    AdjustmentErrorCode, AdjustmentRejected, AdjustmentRequest, AdjustmentResult, ChargeRequest, ChargeResult,
    IPaymentProvider, OperationPayloadConflict, PaymentProviderUnavailable,
)


class PaymentAccountNotFound(LookupError):
    """The token subject no longer identifies an account."""


class PaymentRoleForbidden(PermissionError):
    """Payment method operations require the current Player role."""


class MethodRegistrationUnavailable(RuntimeError):
    """The provider could not register the method."""


class ChargeDispatchRejected(RuntimeError):
    """The operation is missing or the current domain state does not permit the requested phase."""


class ChargeOutcomeRejected(RuntimeError):
    """A provider outcome is incompatible with the attempt or its stored result."""


class AdjustmentStateRejected(RuntimeError):
    """The adjustment cannot take the requested transition in its current state."""


@dataclass(frozen=True)
class RegisteredMethod:
    id: UUID
    registered_at: datetime


AdjustmentKind = Literal["refund", "reversal"]
AdjustmentStatus = Literal["requested", "resolving", "succeeded", "needs_attention"]
PublicPaymentStatus = Literal["pending", "processing", "successful", "failed", "reversed", "refunded"]


@dataclass(frozen=True)
class AdjustmentStatusDetails:
    kind: AdjustmentKind
    status: AdjustmentStatus


@dataclass(frozen=True)
class PaymentStatusDetails:
    status: PublicPaymentStatus
    adjustment: AdjustmentStatusDetails | None


_PAYMENT_STATUS: dict[str | None, PublicPaymentStatus] = {
    None: "pending",
    "queued": "processing",
    "collecting": "processing",
    "stopping": "processing",
    "stopped": "pending",
    "succeeded": "successful",
    "failed": "failed",
}


def project_payment(
    state: str | None, adjustment_kind: str | None, adjustment_state: str | None,
) -> PaymentStatusDetails:
    if adjustment_kind is None:
        return PaymentStatusDetails(_PAYMENT_STATUS[state], None)
    adjustment = AdjustmentStatusDetails(cast(AdjustmentKind, adjustment_kind), cast(AdjustmentStatus, adjustment_state))
    if adjustment.status == "succeeded":
        return PaymentStatusDetails("reversed" if adjustment.kind == "reversal" else "refunded", adjustment)
    return PaymentStatusDetails("processing", adjustment)


def _authorize_player(session: Session, account_id: UUID, *, lock: bool = False) -> None:
    account = find_current_account(session, account_id, lock=lock)
    if account is None:
        raise PaymentAccountNotFound
    if account.role != "player":
        raise PaymentRoleForbidden


def authorize_enrollment_method(session: Session, player_id: UUID, method_id: UUID) -> bool:
    """Check and preserve method ownership within Enrollment's transaction."""
    return lock_owned_method(session, player_id, method_id)


def prepare_enrollment_payments(
    session: Session, *, run_id: UUID | None, enrollment_ids: Sequence[UUID], amount_minor: int, created_at: datetime,
) -> None:
    """Queue original attempts under Enrollment's activity lock and transaction."""
    latest_sequences = read_latest_payment_sequences(session, enrollment_ids)
    payments = [
        PaymentRecord(
            id=uuid4(), enrollment_id=enrollment_id, confirmation_run_id=run_id,
            sequence_no=latest_sequences.get(enrollment_id, 0) + 1,
            amount_minor=amount_minor, state="queued", created_at=created_at,
        )
        for enrollment_id in enrollment_ids
    ]
    attempts = [
        PaymentAttempt(id=uuid4(), payment_id=payment.id, attempt_no=1, state="ready", created_at=created_at)
        for payment in payments
    ]
    add_charge_workflows(session, payments, attempts)


def _charge_key(attempt_id: UUID) -> str:
    return f"charge:{attempt_id}"


def _charge_request(charge: ChargeContext) -> ChargeRequest:
    return ChargeRequest(
        operation_key=_charge_key(charge.attempt.id), amount_minor=charge.payment.amount_minor,
        method_reference=charge.method_reference,
    )


def _valid_attempt_order(charge: ChargeContext) -> bool:
    return charge.attempt.attempt_no == 1 or (charge.attempt.attempt_no == 2 and charge.original_declined)


def request_adjustments(
    session: Session, charges: Sequence[CompensationCharge], checked_at: datetime, *, kind: AdjustmentKind,
) -> None:
    adjustments = [
        PaymentAdjustment(
            id=uuid4(), charge_attempt_id=charge.attempt.id, kind=kind, state="requested",
            requested_at=checked_at,
        )
        for charge in charges if charge.attempt.state == "succeeded" and charge.adjustment is None
    ]
    add_adjustments(session, adjustments)


def stop_collection(charges: Sequence[CompensationCharge], checked_at: datetime) -> None:
    in_flight = {charge.payment.id for charge in charges if charge.attempt.state == "in_flight"}
    for charge in charges:
        # A Ready attempt cannot have reached the provider through the Activity-locked preparation phase.
        if charge.attempt.state == "ready":
            charge.attempt.state = "suppressed"
            charge.attempt.resolved_at = checked_at
        if charge.payment.state in {"queued", "collecting", "stopping"}:
            charge.payment.state = "stopping" if charge.payment.id in in_flight else "stopped"


def _adjustment_request(charge: CompensationCharge, kind: AdjustmentKind) -> AdjustmentRequest:
    adjustment, attempt = charge.adjustment, charge.attempt
    if adjustment is None or adjustment.kind != kind or attempt.state != "succeeded" or not attempt.provider_reference:
        raise AdjustmentStateRejected("Adjustment requires a successful charge reference")
    return AdjustmentRequest(
        kind=kind, operation_key=f"{kind}:{adjustment.id}",
        target_charge_key=attempt.provider_reference, amount_minor=charge.payment.amount_minor,
    )


class Payment:
    def __init__(self, sessions: sessionmaker[Session], provider: IPaymentProvider) -> None:
        self._sessions = sessions
        self._provider = provider

    def prepare_charge(self, charge: ChargeContext, checked_at: datetime) -> ChargeRequest:
        """Prepare an authorized attempt in Enrollment's locked transaction."""
        payment, attempt = charge.payment, charge.attempt
        if not charge.is_current or not _valid_attempt_order(charge):
            raise ChargeDispatchRejected("Charge is no longer the current authorized attempt")
        ready_payment_state = "queued" if attempt.attempt_no == 1 else "collecting"
        if (payment.state, attempt.state) == (ready_payment_state, "ready"):
            payment.state = "collecting"
            attempt.state = "in_flight"
            attempt.dispatch_started_at = checked_at
        elif (payment.state, attempt.state) != ("collecting", "in_flight"):
            raise ChargeDispatchRejected("Charge is unavailable for submission")
        return _charge_request(charge)

    def prepare_stopped_charge_resolution(self, charge: ChargeContext) -> ChargeRequest:
        if charge.attempt.state != "in_flight" or not _valid_attempt_order(charge):
            raise ChargeDispatchRejected("Charge is unavailable for stopped resolution")
        return _charge_request(charge)

    def is_new_outcome(self, charge: ChargeContext, result: ChargeResult) -> bool:
        attempt = charge.attempt
        terminal_states = {"succeeded", "declined", "suppressed"}
        if result.operation_key != _charge_key(attempt.id) or result.outcome not in terminal_states:
            raise ChargeOutcomeRejected("Outcome does not identify a definitive result for this attempt")
        if result.outcome == "succeeded" and not result.provider_reference:
            raise ChargeOutcomeRejected("Successful outcome requires a provider reference")
        if attempt.state in terminal_states:
            if (attempt.state, attempt.provider_reference) == (result.outcome, result.provider_reference):
                return False
            raise ChargeOutcomeRejected("Outcome conflicts with the committed attempt result")
        if (
            attempt.state != "in_flight" or not charge.is_current or not _valid_attempt_order(charge)
            or charge.payment.state not in {"collecting", "stopping"}
        ):
            raise ChargeOutcomeRejected("Attempt is unavailable for outcome application")
        return True

    def apply_charge_outcome(
        self, session: Session, charge: ChargeContext, result: ChargeResult, *,
        checked_at: datetime, collection_authorized: bool,
    ) -> UUID | None:
        """Record a validated new result and return the identity of any additional attempt."""
        payment, attempt = charge.payment, charge.attempt
        if collection_authorized and result.outcome == "suppressed":
            raise ChargeOutcomeRejected("Suppression requires a collection stop")
        attempt.state = result.outcome
        attempt.resolved_at = checked_at
        attempt.provider_reference = result.provider_reference
        if result.outcome == "succeeded":
            payment.state = "succeeded"
        elif not collection_authorized:
            payment.state = "stopped"
        elif attempt.attempt_no == 2:
            payment.state = "failed"
        else:
            additional = PaymentAttempt(
                id=uuid4(), payment_id=payment.id, attempt_no=2, state="ready", created_at=checked_at,
            )
            add_payment_attempt(session, additional)
            return additional.id
        return None

    def submit_charge(self, request: ChargeRequest) -> ChargeResult:
        """Submit or replay after the domain transaction commits."""
        return self._provider.submit_charge(request)

    def resolve_or_suppress_charge(self, request: ChargeRequest) -> ChargeResult:
        """Resolve a stopped charge outside the domain transaction."""
        return self._provider.resolve_or_suppress_charge(request)

    def prepare_adjustment(
        self, charge: CompensationCharge, kind: AdjustmentKind, *, resume: bool,
    ) -> AdjustmentRequest:
        request = _adjustment_request(charge, kind)
        adjustment = charge.adjustment
        allowed = {"requested", "resolving"} if not resume else {"needs_attention"}
        if adjustment is None or adjustment.state not in allowed:
            raise AdjustmentStateRejected("Adjustment is unavailable for dispatch")
        adjustment.state = "resolving"
        adjustment.last_error_code = None
        return request

    def execute_adjustment(self, request: AdjustmentRequest) -> AdjustmentResult | AdjustmentErrorCode:
        try:
            if request.kind == "refund":
                return self._provider.refund(request)
            return self._provider.reverse(request)
        except AdjustmentRejected as error:
            return error.code
        except OperationPayloadConflict:
            return "payload_conflict"

    def apply_adjustment_outcome(
        self, charge: CompensationCharge, request: AdjustmentRequest,
        result: AdjustmentResult | AdjustmentErrorCode, checked_at: datetime,
    ) -> bool:
        if request != _adjustment_request(charge, request.kind):
            raise AdjustmentStateRejected("Outcome does not match the stored adjustment")
        adjustment = charge.adjustment
        if adjustment is None:
            raise AdjustmentStateRejected("Adjustment is missing")
        if isinstance(result, AdjustmentResult):
            if result.operation_key != request.operation_key or not result.provider_reference:
                raise AdjustmentStateRejected("Outcome does not identify this adjustment")
            if adjustment.state == "succeeded":
                if adjustment.provider_reference != result.provider_reference:
                    raise AdjustmentStateRejected("Outcome conflicts with the completed adjustment")
                return False
            if adjustment.state not in {"resolving", "needs_attention"}:
                raise AdjustmentStateRejected("Adjustment has not been dispatched")
            adjustment.state = "succeeded"
            adjustment.completed_at = checked_at
            adjustment.provider_reference = result.provider_reference
            adjustment.last_error_code = None
        else:
            if result not in {"provider_rejected", "invalid_target", "already_adjusted", "payload_conflict"}:
                raise AdjustmentStateRejected("Adjustment outcome has an unknown diagnostic code")
            if adjustment.state in {"succeeded", "needs_attention"}:
                return False
            if adjustment.state != "resolving":
                raise AdjustmentStateRejected("Adjustment has not been dispatched")
            adjustment.state = "needs_attention"
            adjustment.last_error_code = result
        return True

    def list_methods(self, account_id: UUID) -> list[RegisteredMethod]:
        with self._sessions() as session:
            _authorize_player(session, account_id, lock=True)
            return [
                RegisteredMethod(method_id, registered_at)
                for method_id, registered_at in list_payment_methods(session, account_id)
            ]

    def register_method(self, account_id: UUID) -> RegisteredMethod:
        with self._sessions() as session:
            _authorize_player(session, account_id)

        try:
            reference = self._provider.register_method()
        except PaymentProviderUnavailable:
            raise MethodRegistrationUnavailable from None

        with self._sessions.begin() as session:
            # Keep the fresh role and account existence stable through commit.
            _authorize_player(session, account_id, lock=True)
            method = RegisteredMethod(uuid4(), datetime.now(UTC))
            insert_payment_method(
                session, method_id=method.id, player_id=account_id,
                provider_reference=reference, registered_at=method.registered_at,
            )
        return method
