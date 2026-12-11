import re

import pytest

from app.integrations import payment_provider
from app.integrations.payment_provider import PaymentProviderUnavailable, SimulatedPaymentProvider


def test_simulated_references_are_independent_opaque_tokens() -> None:
    provider = SimulatedPaymentProvider()
    references = {provider.register_method() for _ in range(10)}
    assert len(references) == 10
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{43}", reference) for reference in references)


def test_simulated_registration_translates_entropy_failure(monkeypatch) -> None:
    def unavailable(size: int) -> str:
        assert size == 32
        raise OSError("private simulator diagnostics")

    monkeypatch.setattr(payment_provider, "token_urlsafe", unavailable)
    with pytest.raises(PaymentProviderUnavailable) as failure:
        SimulatedPaymentProvider().register_method()
    assert "private simulator diagnostics" not in str(failure.value)
