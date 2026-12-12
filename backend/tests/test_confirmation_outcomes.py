from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.data_access.models import ConfirmationRun, Enrollment, Payment as PaymentRecord, PaymentAttempt
from app.data_access.payments import ChargeContext
from app.modules.payment import ChargeOutcomeRejected, ChargeResult, Payment


@pytest.mark.parametrize(("state", "outcome", "expected"), [
    ("in_flight", "succeeded", True),
    ("succeeded", "succeeded", False),
    ("succeeded", "declined", None),
    ("ready", "succeeded", None),
    ("in_flight", "unknown", None),
])
def test_outcome_validation_distinguishes_new_replayed_and_incompatible_results(state, outcome, expected):
    attempt_id = uuid4()
    key = f"charge:{attempt_id}"
    charge = ChargeContext(
        PaymentRecord(state="collecting"), PaymentAttempt(
            id=attempt_id, attempt_no=1, state=state, provider_reference=key if state == "succeeded" else None,
        ),
        ConfirmationRun(state="collecting"), Enrollment(participation_state="holding_place"),
        "fixture-method", True, False,
    )
    result = ChargeResult(outcome, datetime(2026, 1, 1, tzinfo=UTC), key, key if outcome == "succeeded" else None)
    payment = Payment(Mock(), Mock())
    if expected is None:
        with pytest.raises(ChargeOutcomeRejected):
            payment.is_new_outcome(charge, result)
    else:
        assert payment.is_new_outcome(charge, result) is expected
