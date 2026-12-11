from secrets import token_urlsafe
from typing import Protocol


class PaymentProviderUnavailable(RuntimeError):
    """The provider could not issue a payment method reference."""


class IPaymentProvider(Protocol):
    def register_method(self) -> str:
        """Return an opaque reference for a newly registered method."""
        ...


class SimulatedPaymentProvider:
    def register_method(self) -> str:
        try:
            return token_urlsafe(32)
        except OSError:
            raise PaymentProviderUnavailable from None
