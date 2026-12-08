from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.activity.schedule import (
    ActivityValidationError, parse_copenhagen_wall_time, validate_activity_schedule,
)


START = datetime(2026, 1, 15, 11, tzinfo=UTC)
VALID_FIELDS = {
    "sport": "five-a-side-5",
    "starts_at": START,
    "ends_at": START + timedelta(hours=1),
    "enrollment_deadline_at": START,
    "cancellation_deadline_at": START - timedelta(days=1),
    "minimum_participants": 1,
    "maximum_participants": 4,
    "price_minor": 5000,
}


@pytest.mark.parametrize(
    "wall_time,expected",
    [
        ("2026-01-15T12:00:00+01:00", START),
        ("2026-07-15t12:00:00.1234560+02:00", datetime(2026, 7, 15, 10, 0, 0, 123456, UTC)),
        ("2026-10-25T02:30:00+02:00", datetime(2026, 10, 25, 0, 30, tzinfo=UTC)),
        ("2026-10-25T02:30:00+01:00", datetime(2026, 10, 25, 1, 30, tzinfo=UTC)),
    ],
)
def test_wall_time_parses_to_expected_utc_instant(wall_time: str, expected: datetime) -> None:
    result = parse_copenhagen_wall_time(wall_time)
    assert result == expected
    assert result.tzinfo is UTC


@pytest.mark.parametrize(
    "wall_time",
    [
        "2026-01-15T12:00:00+02:00",
        "2026-07-15T12:00:00+01:00",
        "2026-01-15T12:00:00Z",
        "2026-01-15T12:00:00-00:00",
        "2026-03-29T02:30:00+01:00",
        "2026-03-29T02:30:00+02:00",
        "2026-10-25T02:30:00+03:00",
    ],
)
def test_wall_time_rejects_mismatched_offset_or_nonexistent_time(wall_time: str) -> None:
    with pytest.raises(ValueError, match="must match Europe/Copenhagen"):
        parse_copenhagen_wall_time(wall_time)


@pytest.mark.parametrize(
    "wall_time",
    [
        "", None, True, 20260115, START,
        "2026-01-15", "2026-01-15T12:00:00", "2026-01-15 12:00:00+01:00",
        "2026-01-15T12:00+01:00", "2026-01-15T12:00:00+0100",
        "2026-01-15T12:00:00+01:60", "2026-01-15T12:00:00+24:00",
        "2026-01-15T12:00:00+01:00:01", "2026-01-15T12:00:00+01:00\n",
        "2026-01-15T12:00:00,1+01:00", "2026-01-15T24:00:00+01:00",
        "2026-02-29T12:00:00+01:00", "0001-01-01T00:00:00+01:00",
        "2026-01-15T12:00:00.0000001+01:00", "2017-01-01T00:59:60+01:00",
        "9999-12-31T23:59:59+00:00",
    ],
)
def test_wall_time_rejects_malformed_input(wall_time: object) -> None:
    with pytest.raises(ValueError, match="RFC 3339"):
        parse_copenhagen_wall_time(wall_time)


@pytest.mark.parametrize(
    "start_text,end_text,duration_minutes",
    [
        ("2026-03-29T01:30:00+01:00", "2026-03-29T03:30:00+02:00", 60),
        ("2026-10-25T02:30:00+02:00", "2026-10-25T02:30:00+01:00", 60),
        ("2026-10-25T02:45:00+02:00", "2026-10-25T02:15:00+01:00", 30),
        ("2026-07-14T23:30:00+02:00", "2026-07-15T00:30:00+02:00", 60),
    ],
)
def test_schedule_uses_elapsed_time_across_transitions_and_midnight(
    start_text: str, end_text: str, duration_minutes: int,
) -> None:
    start = parse_copenhagen_wall_time(start_text)
    end = parse_copenhagen_wall_time(end_text)
    validate_activity_schedule(**(VALID_FIELDS | {
        "starts_at": start, "ends_at": end,
        "enrollment_deadline_at": start, "cancellation_deadline_at": start,
    }))
    assert end - start == timedelta(minutes=duration_minutes)


def test_copenhagen_date_is_derived_from_the_start_instant() -> None:
    instant = parse_copenhagen_wall_time("2026-07-15T00:30:00+02:00")
    assert instant.date() == date(2026, 7, 14)
    assert instant.astimezone(ZoneInfo("Europe/Copenhagen")).date() == date(2026, 7, 15)


@pytest.mark.parametrize("fold", [0, 1])
def test_repeated_hour_compares_aware_datetimes_by_instant(fold: int) -> None:
    zone = ZoneInfo("Europe/Copenhagen")
    start = datetime(2026, 10, 25, 2, 30, tzinfo=zone, fold=0)
    end = start.replace(fold=1)
    fields = VALID_FIELDS | {
        "starts_at": start, "ends_at": end,
        "enrollment_deadline_at": start, "cancellation_deadline_at": start.replace(fold=fold),
    }
    if fold == 0:
        validate_activity_schedule(**fields)
    else:
        with pytest.raises(ActivityValidationError, match="deadline") as error:
            validate_activity_schedule(**fields)
        assert error.value.field == "cancellation_deadline_at"


@pytest.mark.parametrize("end_offset", [timedelta(0), timedelta(microseconds=-1)])
def test_end_must_be_strictly_later_in_utc(end_offset: timedelta) -> None:
    end = (START + end_offset).astimezone(ZoneInfo("Europe/Copenhagen"))
    with pytest.raises(ActivityValidationError, match="after the start") as error:
        validate_activity_schedule(**(VALID_FIELDS | {"ends_at": end}))
    assert error.value.field == "ends_at"


def test_microsecond_precision_preserves_a_positive_duration() -> None:
    start = parse_copenhagen_wall_time("2026-01-15T12:00:00.0000010+01:00")
    end = parse_copenhagen_wall_time("2026-01-15T12:00:00.000002+01:00")
    validate_activity_schedule(**(VALID_FIELDS | {"starts_at": start, "ends_at": end}))
    assert end - start == timedelta(microseconds=1)


@pytest.mark.parametrize("deadline_field", ["enrollment_deadline_at", "cancellation_deadline_at"])
def test_each_deadline_independently_accepts_equality_and_rejects_later_time(
    deadline_field: str,
) -> None:
    earlier = START - timedelta(hours=1)
    fields = VALID_FIELDS | {"enrollment_deadline_at": earlier, "cancellation_deadline_at": earlier}
    validate_activity_schedule(**(fields | {deadline_field: START}))
    with pytest.raises(ActivityValidationError, match="at or before") as error:
        validate_activity_schedule(**(fields | {deadline_field: START + timedelta(microseconds=1)}))
    assert error.value.field == deadline_field


@pytest.mark.parametrize("price", [0, 2**53 - 1])
def test_numeric_boundaries_and_long_past_schedule_are_accepted(price: int) -> None:
    validate_activity_schedule(**(VALID_FIELDS | {
        "maximum_participants": 1, "price_minor": price, "ends_at": START + timedelta(days=60),
        "starts_at": START.replace(year=2000),
        "enrollment_deadline_at": START.replace(year=2000),
        "cancellation_deadline_at": START.replace(year=2000),
    }))


@pytest.mark.parametrize("field", ["minimum_participants", "maximum_participants"])
@pytest.mark.parametrize("value", [-1, 0, True, 1.0, 1.5, "1", None, 2**31])
def test_participant_limits_require_positive_postgres_integers(field: str, value: object) -> None:
    with pytest.raises(ActivityValidationError, match="positive integer") as error:
        validate_activity_schedule(**(VALID_FIELDS | {field: value}))
    assert error.value.field == field


def test_participant_limits_accept_the_postgres_integer_maximum() -> None:
    validate_activity_schedule(**(VALID_FIELDS | {
        "minimum_participants": 2**31 - 1, "maximum_participants": 2**31 - 1,
    }))


def test_minimum_cannot_exceed_maximum() -> None:
    with pytest.raises(ActivityValidationError, match="at least the minimum") as error:
        validate_activity_schedule(**(VALID_FIELDS | {"minimum_participants": 5}))
    assert error.value.field == "maximum_participants"


@pytest.mark.parametrize("value", [-1, 2**53, True, 1.0, 1.5, "5000", None])
def test_price_requires_a_nonnegative_safe_integer(value: object) -> None:
    with pytest.raises(ActivityValidationError, match="safe integer") as error:
        validate_activity_schedule(**(VALID_FIELDS | {"price_minor": value}))
    assert error.value.field == "price_minor"


@pytest.mark.parametrize("sport", ["badminton", "football", "five-a-side-5"])
def test_sport_slug_accepts_seeded_and_other_sports(sport: str) -> None:
    validate_activity_schedule(**(VALID_FIELDS | {"sport": sport}))


@pytest.mark.parametrize("sport", ["", "Badminton", " badminton", "a b", "a_b", "a--b", "a-", "æ", 1])
def test_sport_requires_lowercase_slug(sport: object) -> None:
    with pytest.raises(ActivityValidationError, match="lowercase sport slug") as error:
        validate_activity_schedule(**(VALID_FIELDS | {"sport": sport}))
    assert error.value.field == "sport"


@pytest.mark.parametrize("field", ["starts_at", "ends_at", "enrollment_deadline_at", "cancellation_deadline_at"])
@pytest.mark.parametrize("value", [START.replace(tzinfo=None), "2026-01-15T12:00:00+01:00", True])
def test_schedule_validation_requires_aware_datetimes(field: str, value: object) -> None:
    with pytest.raises(ActivityValidationError, match="timezone-aware") as error:
        validate_activity_schedule(**(VALID_FIELDS | {field: value}))
    assert error.value.field == field
