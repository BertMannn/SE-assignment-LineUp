from dataclasses import asdict
from datetime import UTC, date as CalendarDate, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, StrictStr, field_validator

from app.activity.schedule import (
    MAX_PARTICIPANTS, MAX_PRICE_MINOR, SPORT_SLUG_PATTERN, ActivityValidationError,
    parse_copenhagen_wall_time,
)
from app.activity.service import (
    ActivityDetails, ActivityDiscovery, ActivitySchedule, ConfirmationStatus, EnrollmentAvailability,
)
from app.venue.service import CourtSummary, VenueSummary

from .authentication import Success, verified_token_subject
from .errors import unavailable, validation_error


def canonical_uuid(value: object) -> UUID:
    if not isinstance(value, str):
        raise ValueError("Use a canonical UUID string.")
    parsed = UUID(value)
    if str(parsed) != value:
        raise ValueError("Use a canonical UUID string.")
    return parsed


CourtId = Annotated[UUID, BeforeValidator(canonical_uuid), Field(description="Canonical UUID of an in-venue court.")]
CopenhagenTime = Annotated[StrictStr, Field(
    description="Copenhagen wall time with a matching explicit RFC 3339 offset.",
    json_schema_extra={"format": "date-time"},
)]


class PublicationRequest(BaseModel):
    """The end must follow the start, each deadline must be at or before the start, and minimum must not exceed maximum."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    court_id: CourtId
    sport: Annotated[StrictStr, Field(json_schema_extra={"pattern": f"^{SPORT_SLUG_PATTERN}$"})]
    starts_at: CopenhagenTime
    ends_at: CopenhagenTime
    enrollment_deadline_at: CopenhagenTime
    cancellation_deadline_at: CopenhagenTime
    minimum_participants: Annotated[StrictInt, Field(json_schema_extra={"minimum": 1, "maximum": MAX_PARTICIPANTS})]
    maximum_participants: Annotated[StrictInt, Field(json_schema_extra={"minimum": 1, "maximum": MAX_PARTICIPANTS})]
    price_minor: Annotated[StrictInt, Field(
        description="Participation price in DKK minor units.",
        json_schema_extra={"minimum": 0, "maximum": MAX_PRICE_MINOR},
    )]

    def schedule(self) -> ActivitySchedule:
        return ActivitySchedule(
            sport=self.sport,
            starts_at=_parse_time("starts_at", self.starts_at),
            ends_at=_parse_time("ends_at", self.ends_at),
            enrollment_deadline_at=_parse_time("enrollment_deadline_at", self.enrollment_deadline_at),
            cancellation_deadline_at=_parse_time("cancellation_deadline_at", self.cancellation_deadline_at),
            minimum_participants=self.minimum_participants,
            maximum_participants=self.maximum_participants,
            price_minor=self.price_minor,
        )


def _parse_time(field: str, value: str) -> datetime:
    try:
        return parse_copenhagen_wall_time(value)
    except ValueError as error:
        raise ActivityValidationError(field, str(error)) from None


class ActivityResponse(BaseModel):
    id: UUID
    sport: str
    venue: VenueSummary
    court: CourtSummary
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    enrollment_deadline_at: AwareDatetime
    cancellation_deadline_at: AwareDatetime
    minimum_participants: int
    maximum_participants: int
    participant_count: int
    remaining_capacity: int
    price_minor: int
    currency: Literal["DKK"]
    confirmation_status: ConfirmationStatus
    enrollment_availability: EnrollmentAvailability

    @field_validator("starts_at", "ends_at", "enrollment_deadline_at", "cancellation_deadline_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


def activity_response(activity: ActivityDetails) -> ActivityResponse:
    return ActivityResponse(
        id=activity.id, venue=activity.venue, court=activity.court,
        participant_count=activity.availability.participant_count,
        remaining_capacity=activity.availability.remaining_capacity,
        currency="DKK", confirmation_status=activity.confirmation_status,
        enrollment_availability=activity.availability.enrollment_availability,
        **asdict(activity.schedule),
    )


class DiscoveryFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sport: Annotated[str, Field(pattern=f"^{SPORT_SLUG_PATTERN}$")] | None = None
    location: Annotated[str, Field(description="Case-insensitive literal substring of the venue location.")] | None = None
    date: Annotated[CalendarDate, Field(description="Activity start date in Europe/Copenhagen.")] | None = None

    @field_validator("location")
    @classmethod
    def valid_location(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or "\x00" in value):
            raise ValueError("Enter a nonblank location without null characters.")
        return value

    @field_validator("date", mode="before")
    @classmethod
    def valid_date(cls, value: str | None) -> CalendarDate | None:
        if value is None:
            return None
        if isinstance(value, str):
            try:
                parsed = CalendarDate.fromisoformat(value)
            except ValueError:
                pass
            else:
                if parsed.isoformat() == value:
                    return parsed
        raise ValueError("Use a calendar date in YYYY-MM-DD format.")


def _activity_discovery(request: Request) -> ActivityDiscovery:
    service = request.app.state.activity_discovery
    if service is None:
        raise unavailable()
    return service


def discover_activities(
    request: Request,
    filters: Annotated[DiscoveryFilters, Query()],
    service: Annotated[ActivityDiscovery, Depends(_activity_discovery)],
) -> Success[list[ActivityResponse]]:
    if any(len(request.query_params.getlist(name)) > 1 for name in DiscoveryFilters.model_fields):
        raise validation_error()
    return Success[list[ActivityResponse]](data=[
        activity_response(activity) for activity in service.list_available(
            filters.sport, location=filters.location, start_date=filters.date,
        )
    ])


def activity_details(
    activity_id: Annotated[UUID, BeforeValidator(canonical_uuid)],
    service: Annotated[ActivityDiscovery, Depends(_activity_discovery)],
) -> Success[ActivityResponse]:
    return Success[ActivityResponse](data=activity_response(service.get(activity_id)))


def venue_activities(
    request: Request, account_id: Annotated[UUID, Depends(verified_token_subject)],
) -> Success[list[ActivityResponse]]:
    service = request.app.state.activity_monitoring
    if service is None:
        raise unavailable()
    return Success[list[ActivityResponse]](data=[activity_response(row) for row in service.list(account_id)])


def publish_activity(
    body: PublicationRequest, request: Request,
    account_id: Annotated[UUID, Depends(verified_token_subject)],
) -> Success[ActivityResponse]:
    service = request.app.state.activity_publication
    if service is None:
        raise unavailable()
    published = service.publish(account_id, body.court_id, body.schedule())
    return Success[ActivityResponse](data=activity_response(published))
