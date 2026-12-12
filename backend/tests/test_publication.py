from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from app.activity.service import (
    ActivityAvailability, derive_activity_availability, read_activity_availability,
)
from app.data_access.models import Activity
from app.enrollment import service as enrollment


NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


@pytest.mark.parametrize("state,deadline_offset,count,expected", [
    ("cancelled", -1, 2, "cancelled"),
    ("cancelled", 1, 0, "cancelled"),
    ("payment_processing", 0, 2, "closed"),
    ("confirmed", -1, 0, "closed"),
    ("payment_processing", 1, 0, "payment_processing"),
    ("payment_processing", 1, 2, "payment_processing"),
    ("pending", 1, 2, "full"),
    ("confirmed", 1, 2, "full"),
    ("pending", 1, 3, "full"),
    ("pending", 1, 0, "available"),
    ("pending", 0, 0, "closed"),
    ("pending", -1, 0, "closed"),
    ("confirmed", 1, 1, "available"),
])
def test_activity_availability_precedence(state, deadline_offset, count, expected) -> None:
    result = derive_activity_availability(
        confirmation_state=state, maximum_participants=2,
        enrollment_deadline_at=NOW + timedelta(microseconds=deadline_offset),
        participant_count=count, checked_at=NOW,
    )
    assert result == ActivityAvailability(count, 2 - count, expected)


def test_equivalent_offsets_are_closed_at_the_same_instant() -> None:
    deadline = NOW.astimezone(timezone(timedelta(hours=1)))
    checked_at = NOW.astimezone(timezone(timedelta(hours=-5)))
    assert derive_activity_availability(
        confirmation_state="pending", maximum_participants=2, enrollment_deadline_at=deadline,
        participant_count=0, checked_at=checked_at,
    ).enrollment_availability == "closed"


def test_repeated_copenhagen_hour_is_ordered_by_instant() -> None:
    copenhagen = ZoneInfo("Europe/Copenhagen")
    first = datetime(2026, 10, 25, 2, 45, tzinfo=copenhagen, fold=0)
    second = datetime(2026, 10, 25, 2, 15, tzinfo=copenhagen, fold=1)
    assert derive_activity_availability(
        confirmation_state="pending", maximum_participants=2, enrollment_deadline_at=second,
        participant_count=0, checked_at=first,
    ).enrollment_availability == "available"


@pytest.mark.parametrize("naive", ["deadline", "checked_at"])
def test_availability_rejects_naive_timestamps(naive: str) -> None:
    deadline = NOW.replace(tzinfo=None) if naive == "deadline" else NOW
    checked_at = NOW.replace(tzinfo=None) if naive == "checked_at" else NOW
    with pytest.raises(ValueError, match="timezone-aware"):
        derive_activity_availability(
            confirmation_state="pending", maximum_participants=2, enrollment_deadline_at=deadline,
            participant_count=0, checked_at=checked_at,
        )


@pytest.mark.parametrize("activity_ids", [[], [UUID(int=1)]], ids=["empty", "nonempty"])
def test_batch_availability_rejects_naive_reference_before_querying(activity_ids: list[UUID]) -> None:
    session = Mock()
    with pytest.raises(ValueError, match="timezone-aware"):
        read_activity_availability(session, activity_ids, checked_at=NOW.replace(tzinfo=None))
    session.execute.assert_not_called()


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
    held = [Mock(participation_state="holding_place", ended_at=None)]
    monkeypatch.setattr(enrollment, "database_clock", clock)
    monkeypatch.setattr(enrollment, "find_unsettled_run", Mock(return_value=None))
    monkeypatch.setattr("app.enrollment.compensation.read_held_enrollments", Mock(return_value=held))
    activity = Activity(
        confirmation_state=state,
        enrollment_deadline_at=NOW + timedelta(microseconds=deadline_offset),
    )
    enrollment.expire_unconfirmed_activity(session, activity)
    assert activity.confirmation_state == expected
    if state != "confirmed":
        clock.assert_called_once_with(session)
    else:
        clock.assert_not_called()
    if expected == "cancelled":
        assert held[0].participation_state == "cancelled_by_activity"
        assert held[0].ended_at == NOW
    else:
        assert held[0].participation_state == "holding_place"
        assert held[0].ended_at is None
