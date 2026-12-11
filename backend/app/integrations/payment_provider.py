from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from secrets import token_urlsafe
from typing import Literal, Protocol, cast
from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.data_access.database import DatabaseConnectionError
from app.data_access.sim_provider_operations import find_operation, record_adjustment, record_charge_decision


ChargeDecision = Literal["succeeded", "declined"]
ChargeOutcome = Literal["succeeded", "declined", "suppressed"]
AdjustmentKind = Literal["refund", "reversal"]
AdjustmentErrorCode = Literal["provider_rejected", "invalid_target", "already_adjusted", "payload_conflict"]


class PaymentProviderUnavailable(RuntimeError):
    """The provider did not return a definitive result."""


class OperationPayloadConflict(ValueError):
    """The operation key already belongs to a different request."""


class AdjustmentRejected(RuntimeError):
    """A definitive provider rejection with a safe diagnostic code."""

    def __init__(self, code: AdjustmentErrorCode) -> None:
        self.code = code
        super().__init__(code)


def _validate_operation_key(key: str, kind: str) -> None:
    namespace, _, identifier = key.partition(":")
    try:
        canonical_key = f"{kind}:{UUID(identifier)}"
    except ValueError:
        raise ValueError(f"Invalid {kind} operation key") from None
    if namespace != kind or key != canonical_key:
        raise ValueError(f"Invalid {kind} operation key")


def _valid_amount(amount_minor: int) -> bool:
    return type(amount_minor) is int and 0 <= amount_minor <= 2**63 - 1


@dataclass(frozen=True)
class ChargeRequest:
    operation_key: str = field(repr=False)
    amount_minor: int
    method_reference: str = field(repr=False)

    def __post_init__(self) -> None:
        _validate_operation_key(self.operation_key, "charge")
        if not _valid_amount(self.amount_minor):
            raise ValueError("Invalid charge amount")
        if not self.method_reference:
            raise ValueError("Missing charge method reference")


@dataclass(frozen=True)
class ChargeResult:
    outcome: ChargeOutcome
    decided_at: datetime
    operation_key: str = field(repr=False)
    provider_reference: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class AdjustmentRequest:
    kind: AdjustmentKind
    operation_key: str = field(repr=False)
    target_charge_key: str = field(repr=False)
    amount_minor: int

    def __post_init__(self) -> None:
        if self.kind not in ("refund", "reversal"):
            raise ValueError("Invalid adjustment kind")
        _validate_operation_key(self.operation_key, self.kind)
        if not self.target_charge_key or not _valid_amount(self.amount_minor):
            raise ValueError("Invalid adjustment target or amount")


@dataclass(frozen=True)
class AdjustmentResult:
    operation_key: str = field(repr=False)
    provider_reference: str = field(repr=False)
    decided_at: datetime


class IPaymentProvider(Protocol):
    def register_method(self) -> str:
        """Return an opaque reference for a newly registered method."""
        ...

    def submit_charge(self, request: ChargeRequest) -> ChargeResult:
        """Submit or replay an authorized charge under the same key."""
        ...

    def resolve_or_suppress_charge(self, request: ChargeRequest) -> ChargeResult:
        """Recover an existing outcome or durably prevent a charge under this key."""
        ...

    def refund(self, request: AdjustmentRequest) -> AdjustmentResult:
        """Return the full amount of a successful charge for an eligible cancellation."""
        ...

    def reverse(self, request: AdjustmentRequest) -> AdjustmentResult:
        """Reverse the full amount of a successful charge from an abandoned run."""
        ...


class SimulatedPaymentProvider:
    def __init__(
        self, sessions: sessionmaker[Session], *, decide_charge: Callable[[ChargeRequest], ChargeDecision] | None = None,
        allow_adjustment: Callable[[AdjustmentRequest], bool] | None = None,
    ) -> None:
        self._sessions = sessions
        self._decide_charge = decide_charge
        self._allow_adjustment = allow_adjustment

    def register_method(self) -> str:
        try:
            return token_urlsafe(32)
        except OSError:
            raise PaymentProviderUnavailable from None

    def submit_charge(self, request: ChargeRequest) -> ChargeResult:
        return self._decide_operation(request, suppress=False)

    def resolve_or_suppress_charge(self, request: ChargeRequest) -> ChargeResult:
        return self._decide_operation(request, suppress=True)

    def refund(self, request: AdjustmentRequest) -> AdjustmentResult:
        return self._adjust(request, expected_kind="refund")

    def reverse(self, request: AdjustmentRequest) -> AdjustmentResult:
        return self._adjust(request, expected_kind="reversal")

    def _adjust(self, request: AdjustmentRequest, *, expected_kind: AdjustmentKind) -> AdjustmentResult:
        if request.kind != expected_kind:
            raise ValueError("Adjustment kind does not match the provider operation")
        try:
            with self._sessions.begin() as session:
                operation = find_operation(session, request.operation_key)
                if operation is None:
                    charge = find_operation(session, request.target_charge_key)
                    if charge is None or (charge.kind, charge.outcome, charge.amount_minor) != (
                        "charge", "succeeded", request.amount_minor,
                    ):
                        raise AdjustmentRejected("invalid_target")
                    if self._allow_adjustment is not None and not self._allow_adjustment(request):
                        raise AdjustmentRejected("provider_rejected")
                    operation = record_adjustment(
                        session, operation_key=request.operation_key, kind=request.kind,
                        target_charge_key=request.target_charge_key, amount_minor=request.amount_minor,
                    )
                    if operation is None:
                        raise AdjustmentRejected("already_adjusted")
                if (operation.kind, operation.target_charge_key, operation.amount_minor) != (
                    request.kind, request.target_charge_key, request.amount_minor,
                ):
                    raise OperationPayloadConflict("Adjustment payload does not match the stored request")
                result = AdjustmentResult(operation.operation_key, operation.operation_key, operation.decided_at)
            return result
        except (DatabaseConnectionError, DBAPIError, OSError):
            raise PaymentProviderUnavailable("Adjustment outcome is unknown") from None

    def _decide_operation(self, request: ChargeRequest, *, suppress: bool) -> ChargeResult:
        try:
            with self._sessions.begin() as session:
                operation = find_operation(session, request.operation_key)
                if operation is None:
                    outcome: ChargeOutcome = "suppressed" if suppress else "succeeded"
                    if not suppress and self._decide_charge is not None:
                        # This decision only proposes an outcome. The committed ledger insert is the effect.
                        outcome = self._decide_charge(request)
                        if outcome not in ("succeeded", "declined"):
                            raise ValueError("Invalid simulated charge decision")
                    operation = record_charge_decision(
                        session, operation_key=request.operation_key, amount_minor=request.amount_minor,
                        method_reference=request.method_reference, outcome=outcome,
                    )

                if (operation.kind, operation.amount_minor, operation.method_reference, operation.target_charge_key) != (
                    "charge", request.amount_minor, request.method_reference, None,
                ):
                    raise OperationPayloadConflict("Charge operation payload does not match the stored request")
                result = ChargeResult(
                    cast(ChargeOutcome, operation.outcome), operation.decided_at, operation.operation_key,
                    provider_reference=operation.operation_key if operation.outcome == "succeeded" else None,
                )
            return result
        except (DatabaseConnectionError, DBAPIError, OSError):
            raise PaymentProviderUnavailable("Charge outcome is unknown") from None
