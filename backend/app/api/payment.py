from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from app.modules.payment import Payment, RegisteredMethod

from .authentication import Success, verified_token_subject
from .errors import unavailable


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class PaymentMethodResponse(BaseModel):
    id: UUID
    kind: Literal["simulated"]
    registered_at: AwareDatetime

    @field_validator("registered_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


def _method_response(method: RegisteredMethod) -> PaymentMethodResponse:
    return PaymentMethodResponse(id=method.id, kind="simulated", registered_at=method.registered_at)


def _payment(request: Request) -> Payment:
    service = request.app.state.payment
    if service is None:
        raise unavailable()
    return service


def list_payment_methods(
    account_id: Annotated[UUID, Depends(verified_token_subject)],
    service: Annotated[Payment, Depends(_payment)],
) -> Success[list[PaymentMethodResponse]]:
    return Success[list[PaymentMethodResponse]](data=[
        _method_response(method) for method in service.list_methods(account_id)
    ])


def register_payment_method(
    body: RegistrationRequest,
    account_id: Annotated[UUID, Depends(verified_token_subject)],
    service: Annotated[Payment, Depends(_payment)],
) -> Success[PaymentMethodResponse]:
    return Success[PaymentMethodResponse](data=_method_response(service.register_method(account_id)))
