from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.data_access.adjustments import CompensationCharge
from app.data_access.models import Payment, PaymentAttempt
from app.modules.payment import stop_collection


@pytest.mark.parametrize(("state", "attempt_state", "payment_after", "attempt_after"), [
    ("queued", "ready", "stopped", "suppressed"),
    ("collecting", "ready", "stopped", "suppressed"),
    ("collecting", "in_flight", "stopping", "in_flight"),
    ("succeeded", "succeeded", "succeeded", "succeeded"),
])
def test_stop_collection_distinguishes_unsent_from_possible_provider_effect(
    state, attempt_state, payment_after, attempt_after,
):
    checked_at = datetime.now(UTC)
    payment = Payment(id=uuid4(), state=state)
    attempt = PaymentAttempt(state=attempt_state)
    stop_collection([CompensationCharge(payment, attempt, None)], checked_at)
    assert payment.state == payment_after
    assert attempt.state == attempt_after
    assert attempt.resolved_at == (checked_at if attempt_after == "suppressed" else None)
