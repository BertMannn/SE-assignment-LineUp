import pytest

from app.modules.payment import project_payment


@pytest.mark.parametrize(("state", "public"), [
    (None, "pending"), ("stopped", "pending"), ("queued", "processing"), ("collecting", "processing"),
    ("stopping", "processing"), ("succeeded", "successful"), ("failed", "failed"),
])
def test_payment_status_without_adjustment(state, public):
    status = project_payment(state, None, None)
    assert (status.status, status.adjustment) == (public, None)


@pytest.mark.parametrize(("kind", "terminal"), [("reversal", "reversed"), ("refund", "refunded")])
@pytest.mark.parametrize("adjustment", ["requested", "resolving", "needs_attention", "succeeded"])
def test_adjustment_status_changes_payment_only_after_success(kind, terminal, adjustment):
    status = project_payment("succeeded", kind, adjustment)
    assert status.status == (terminal if adjustment == "succeeded" else "processing")
    assert (status.adjustment.kind, status.adjustment.status) == (kind, adjustment)
