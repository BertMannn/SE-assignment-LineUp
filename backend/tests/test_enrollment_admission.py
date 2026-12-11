from datetime import UTC, datetime, timedelta

import pytest

from app.data_access.models import Activity
from app.enrollment.service import AdmissionRequiresPaymentWorkflow, EnrollmentRejected, _check_admission


CUTOFF = datetime(2030, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("offset, accepted", [(-1, True), (0, False), (1, False)])
def test_admission_deadline_is_strict(offset, accepted):
    activity = Activity(
        confirmation_state="pending", enrollment_deadline_at=CUTOFF,
        minimum_participants=3, maximum_participants=4,
    )
    arguments = dict(count=1, already_held=False, checked_at=CUTOFF + timedelta(microseconds=offset))
    if accepted:
        _check_admission(activity, **arguments)
    else:
        with pytest.raises(EnrollmentRejected, match="^ENROLLMENT_CLOSED$"):
            _check_admission(activity, **arguments)


def test_confirmed_admission_is_gated():
    activity = Activity(
        confirmation_state="confirmed", enrollment_deadline_at=CUTOFF,
        minimum_participants=2, maximum_participants=4,
    )
    with pytest.raises(AdmissionRequiresPaymentWorkflow):
        _check_admission(activity, count=0, already_held=False, checked_at=CUTOFF - timedelta(seconds=1))


def test_pending_threshold_passes_admission_guards_before_cutoff():
    activity = Activity(
        confirmation_state="pending", enrollment_deadline_at=CUTOFF,
        minimum_participants=2, maximum_participants=4,
    )
    _check_admission(activity, count=1, already_held=False, checked_at=CUTOFF - timedelta(microseconds=1))


@pytest.mark.parametrize(("state", "checked_at", "code"), [
    ("cancelled", CUTOFF, "ACTIVITY_CANCELLED"),
    ("payment_processing", CUTOFF, "ENROLLMENT_CLOSED"),
    ("payment_processing", CUTOFF - timedelta(seconds=1), "ACTIVITY_PAYMENT_PROCESSING"),
    ("pending", CUTOFF - timedelta(seconds=1), "ACTIVITY_FULL"),
])
def test_activity_gate_precedence_with_no_capacity(state, checked_at, code):
    activity = Activity(
        confirmation_state=state, enrollment_deadline_at=CUTOFF,
        minimum_participants=2, maximum_participants=2,
    )
    with pytest.raises(EnrollmentRejected, match=f"^{code}$"):
        _check_admission(activity, count=2, already_held=False, checked_at=checked_at)
