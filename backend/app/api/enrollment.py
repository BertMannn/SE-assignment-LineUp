from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request, Response
from pydantic import UUID4, AwareDatetime, BaseModel, BeforeValidator, ConfigDict, field_validator

from app.enrollment.service import EnrollmentStatus
from app.enrollment.status import EnrollmentDetails, ParticipationStatus
from app.modules.payment import PaymentStatusDetails

from .activity import ActivityResponse, activity_response, canonical_uuid
from .authentication import Success, verified_token_subject
from .errors import unavailable


CanonicalId = Annotated[UUID, BeforeValidator(canonical_uuid)]
NewEnrollmentId = Annotated[UUID4, BeforeValidator(canonical_uuid)]
PlayerId = Annotated[UUID, Depends(verified_token_subject)]


class JoinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    payment_method_id: CanonicalId


class CancellationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class EnrollmentResponse(BaseModel):
    id: UUID
    activity: ActivityResponse
    payment_method_id: UUID
    accepted_at: AwareDatetime
    ended_at: AwareDatetime | None
    participation_status: ParticipationStatus
    cancellation_allowed: bool
    payment: PaymentStatusDetails

    @field_validator("accepted_at", "ended_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


def _response(enrollment: EnrollmentDetails) -> EnrollmentResponse:
    return EnrollmentResponse(
        id=enrollment.id, activity=activity_response(enrollment.activity), payment_method_id=enrollment.payment_method_id,
        accepted_at=enrollment.accepted_at, ended_at=enrollment.ended_at,
        participation_status=enrollment.participation_status, cancellation_allowed=enrollment.cancellation_allowed,
        payment=enrollment.payment,
    )


def _status_service(request: Request) -> EnrollmentStatus:
    service = request.app.state.enrollment_status
    if service is None:
        raise unavailable()
    return service


StatusService = Annotated[EnrollmentStatus, Depends(_status_service)]


def join_activity(
    activity_id: CanonicalId, enrollment_id: NewEnrollmentId, body: JoinRequest, request: Request,
    response: Response, account_id: PlayerId,
) -> Success[EnrollmentResponse]:
    admission = request.app.state.enrollment_admission
    if admission is None:
        raise unavailable()
    result = admission.join(account_id, activity_id=activity_id, enrollment_id=enrollment_id,
                            payment_method_id=body.payment_method_id)
    if result.created:
        response.headers["Location"] = f"/api/v1/me/enrollments/{enrollment_id}"
    else:
        response.status_code = 200
    return Success[EnrollmentResponse](data=_response(result.details))


def enrollment_history(account_id: PlayerId, status: StatusService) -> Success[list[EnrollmentResponse]]:
    return Success[list[EnrollmentResponse]](data=[_response(row) for row in status.list(account_id)])


def enrollment_detail(
    enrollment_id: CanonicalId, account_id: PlayerId, status: StatusService,
) -> Success[EnrollmentResponse]:
    return Success[EnrollmentResponse](data=_response(status.get(account_id, enrollment_id)))


def cancel_enrollment(
    enrollment_id: CanonicalId, body: CancellationRequest, request: Request, account_id: PlayerId,
) -> Success[EnrollmentResponse]:
    service = request.app.state.enrollment_cancellation
    if service is None:
        raise unavailable()
    return Success[EnrollmentResponse](data=_response(service.cancel(account_id, enrollment_id)))
