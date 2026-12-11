from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from secrets import token_urlsafe
from typing import Literal, Protocol, cast
from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.data_access.database import DatabaseConnectionError
from app.data_access.sim_provider_operations import find_operation, record_charge_decision


ChargeDecision = Literal["succeeded", "declined"]
ChargeOutcome = Literal["succeeded", "declined", "suppressed"]


class PaymentProviderUnavailable(RuntimeError):
    """The provider did not return a definitive result."""


class OperationPayloadConflict(ValueError):
    """The operation key already belongs to a different request."""


@dataclass(frozen=True)
class ChargeRequest:
    operation_key: str = field(repr=False)
    amount_minor: int
    method_reference: str = field(repr=False)

    def __post_init__(self) -> None:
        namespace, _, identifier = self.operation_key.partition(":")
        try:
            canonical_key = f"charge:{UUID(identifier)}"
        except ValueError:
            raise ValueError("Invalid charge operation key") from None
        if namespace != "charge" or self.operation_key != canonical_key:
            raise ValueError("Invalid charge operation key")
        if type(self.amount_minor) is not int or not 0 <= self.amount_minor <= 2**63 - 1:
            raise ValueError("Invalid charge amount")
        if not self.method_reference:
            raise ValueError("Missing charge method reference")


@dataclass(frozen=True)
class ChargeResult:
    outcome: ChargeOutcome
    decided_at: datetime
    operation_key: str = field(repr=False)
    provider_reference: str | None = field(default=None, repr=False)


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


class SimulatedPaymentProvider:
    def __init__(
        self, sessions: sessionmaker[Session], *, decide_charge: Callable[[ChargeRequest], ChargeDecision] | None = None,
    ) -> None:
        self._sessions = sessions
        self._decide_charge = decide_charge

    def register_method(self) -> str:
        try:
            return token_urlsafe(32)
        except OSError:
            raise PaymentProviderUnavailable from None

    def submit_charge(self, request: ChargeRequest) -> ChargeResult:
        return self._decide_operation(request, suppress=False)

    def resolve_or_suppress_charge(self, request: ChargeRequest) -> ChargeResult:
        return self._decide_operation(request, suppress=True)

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
