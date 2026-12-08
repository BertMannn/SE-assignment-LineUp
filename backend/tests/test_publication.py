from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.activity.service import enrollment_availability
from app.data_access.models import Activity
from app.enrollment import service as enrollment


NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


@pytest.mark.parametrize("state,deadline_offset,count,expected", [
    ("cancelled", -1, 2, "cancelled"),
    ("payment_processing", 0, 2, "closed"),
    ("confirmed", -1, 0, "closed"),
    ("payment_processing", 1, 2, "payment_processing"),
    ("pending", 1, 2, "full"),
    ("confirmed", 1, 1, "available"),
])
def test_activity_availability_precedence(state, deadline_offset, count, expected) -> None:
    activity = Activity(
        confirmation_state=state, maximum_participants=2,
        enrollment_deadline_at=NOW + timedelta(microseconds=deadline_offset),
    )
    assert enrollment_availability(activity, participant_count=count, checked_at=NOW) == expected


@pytest.mark.parametrize("state,deadline_offset,expected", [
    ("pending", 0, "cancelled"),
    ("payment_processing", -1, "cancelled"),
    ("pending", 1, "pending"),
    ("payment_processing", 1, "payment_processing"),
    ("confirmed", -1, "confirmed"),
    ("cancelled", -1, "cancelled"),
])
def test_enrollment_expiry_transition_at_database_cutoff(state, deadline_offset, expected, monkeypatch) -> None:
    session = Mock()
    clock = Mock(return_value=NOW)
    monkeypatch.setattr(enrollment, "database_clock", clock)
    activity = Activity(
        confirmation_state=state,
        enrollment_deadline_at=NOW + timedelta(microseconds=deadline_offset),
    )
    enrollment.expire_unconfirmed_activity(session, activity)
    assert activity.confirmation_state == expected
    if state in {"pending", "payment_processing"}:
        clock.assert_called_once_with(session)
    else:
        clock.assert_not_called()
