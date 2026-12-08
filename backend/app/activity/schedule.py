import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo


_COPENHAGEN = ZoneInfo("Europe/Copenhagen")
_RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6}0*)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
SPORT_SLUG_PATTERN = r"[a-z0-9]+(?:-[a-z0-9]+)*"
MAX_PARTICIPANTS = 2**31 - 1  # PostgreSQL integer
MAX_PRICE_MINOR = 2**53 - 1
_SPORT_SLUG = re.compile(SPORT_SLUG_PATTERN)


class ActivityValidationError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def parse_copenhagen_wall_time(value: str) -> datetime:
    """Convert an offset-disambiguated Copenhagen wall time to a UTC instant."""
    if not isinstance(value, str) or _RFC3339.fullmatch(value) is None:
        raise ValueError("Use an RFC 3339 timestamp with an explicit offset and microsecond precision.")
    if value.endswith("z"):
        value = value[:-1] + "Z"
    try:
        supplied = datetime.fromisoformat(value)
        instant = supplied.astimezone(UTC)
        local = instant.astimezone(_COPENHAGEN)
    except (ValueError, OverflowError) as error:
        raise ValueError("Use a valid RFC 3339 timestamp.") from error

    # A UTC round trip resolves folds using the input offset and detects spring gaps.
    if local.replace(tzinfo=None) != supplied.replace(tzinfo=None) or (
        local.utcoffset() != supplied.utcoffset()
    ):
        raise ValueError("The wall time and offset must match Europe/Copenhagen.")
    return instant


def _utc_instant(field: str, value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ActivityValidationError(field, "Use a timezone-aware timestamp.")
    try:
        return value.astimezone(UTC)
    except OverflowError as error:
        raise ActivityValidationError(field, "Use a timestamp representable in UTC.") from error


def validate_activity_schedule(
    *,
    sport: str,
    starts_at: datetime,
    ends_at: datetime,
    enrollment_deadline_at: datetime,
    cancellation_deadline_at: datetime,
    minimum_participants: int,
    maximum_participants: int,
    price_minor: int,
) -> None:
    """Validate the publication fields after parsing wall times into instants."""
    if not isinstance(sport, str) or _SPORT_SLUG.fullmatch(sport) is None:
        raise ActivityValidationError("sport", "Use a lowercase sport slug.")

    for field, value in (
        ("minimum_participants", minimum_participants),
        ("maximum_participants", maximum_participants),
    ):
        if type(value) is not int or not 1 <= value <= MAX_PARTICIPANTS:
            raise ActivityValidationError(
                field, f"Use a positive integer participant limit of at most {MAX_PARTICIPANTS}."
            )
    if minimum_participants > maximum_participants:
        raise ActivityValidationError(
            "maximum_participants", "The maximum must be at least the minimum."
        )
    if type(price_minor) is not int or not 0 <= price_minor <= MAX_PRICE_MINOR:
        raise ActivityValidationError(
            "price_minor", "Use a nonnegative JavaScript safe integer in DKK minor units."
        )

    start = _utc_instant("starts_at", starts_at)
    if _utc_instant("ends_at", ends_at) <= start:
        raise ActivityValidationError("ends_at", "The end must be after the start.")
    for field, deadline in (
        ("enrollment_deadline_at", enrollment_deadline_at),
        ("cancellation_deadline_at", cancellation_deadline_at),
    ):
        if _utc_instant(field, deadline) > start:
            raise ActivityValidationError(field, "The deadline must be at or before the start.")
