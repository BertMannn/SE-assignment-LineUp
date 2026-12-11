import re
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.integrations import payment_provider
from app.integrations.payment_provider import ChargeRequest, PaymentProviderUnavailable, SimulatedPaymentProvider


def test_simulated_references_are_independent_opaque_tokens() -> None:
    sessions = Mock()
    provider = SimulatedPaymentProvider(sessions)
    references = {provider.register_method() for _ in range(10)}
    assert len(references) == 10
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{43}", reference) for reference in references)
    sessions.begin.assert_not_called()


def test_simulated_registration_translates_entropy_failure(monkeypatch) -> None:
    def unavailable(size: int) -> str:
        assert size == 32
        raise OSError("private simulator diagnostics")

    monkeypatch.setattr(payment_provider, "token_urlsafe", unavailable)
    with pytest.raises(PaymentProviderUnavailable) as failure:
        SimulatedPaymentProvider(Mock()).register_method()
    assert "private simulator diagnostics" not in str(failure.value)


@pytest.mark.parametrize("key", ["", "charge:bad", f"refund:{uuid4()}", f"charge:{uuid4().hex}"])
def test_charge_request_rejects_noncanonical_operation_keys(key):
    with pytest.raises(ValueError, match="Invalid charge operation key"):
        ChargeRequest(key, 0, "fixture-method")


@pytest.mark.parametrize("amount", [-1, 1.5, True, 2**63])
def test_charge_request_rejects_invalid_minor_units(amount):
    with pytest.raises(ValueError, match="Invalid charge amount"):
        ChargeRequest(f"charge:{uuid4()}", amount, "fixture-method")


def test_charge_request_does_not_display_private_provider_fields():
    key = f"charge:{uuid4()}"
    request = ChargeRequest(key, 0, "private-fixture-method")
    assert key not in repr(request)
    assert request.method_reference not in repr(request)
    with pytest.raises(ValueError, match="Missing charge method reference"):
        ChargeRequest(key, 0, "")
