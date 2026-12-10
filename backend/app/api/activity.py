from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Request
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, StrictStr

from app.activity.schedule import (
    MAX_PARTICIPANTS, MAX_PRICE_MINOR, SPORT_SLUG_PATTERN, ActivityValidationError,
    parse_copenhagen_wall_time,
)
from app.activity.service import ActivitySchedule, EnrollmentAvailability
from app.venue.service import CourtSummary, VenueSummary

from .authentication import Success, verified_token_subject
from .errors import unavailable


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
    starts_at: datetime
    ends_at: datetime
    enrollment_deadline_at: datetime
    cancellation_deadline_at: datetime
    minimum_participants: int
    maximum_participants: int
    participant_count: int
    remaining_capacity: int
    price_minor: int
    currency: Literal["DKK"]
    confirmation_status: Literal["pending", "payment_processing", "confirmed", "cancelled"]
    enrollment_availability: EnrollmentAvailability


def publish_activity(
    body: PublicationRequest, request: Request,
    account_id: Annotated[UUID, Depends(verified_token_subject)],
) -> Success[ActivityResponse]:
    service = request.app.state.activity_publication
    if service is None:
        raise unavailable()
    published = service.publish(account_id, body.court_id, body.schedule())
    return Success[ActivityResponse](data=ActivityResponse(
        id=published.id, venue=published.venue, court=published.court,
        participant_count=published.availability.participant_count,
        remaining_capacity=published.availability.remaining_capacity,
        currency="DKK", confirmation_status="pending",
        enrollment_availability=published.availability.enrollment_availability,
        **asdict(published.schedule),
    ))
