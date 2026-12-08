from collections.abc import Callable
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from fastapi import Depends, Request, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from app.authentication.passwords import MAX_PASSWORD_LENGTH
from app.authentication.service import Account, Authentication, LoginSession

from .errors import APIError, invalid_token, role_forbidden, unavailable


T = TypeVar("T")


class Success(BaseModel, Generic[T]):
    data: T


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    email: StrictStr
    password: Annotated[StrictStr, Field(max_length=MAX_PASSWORD_LENGTH, repr=False)]


def authentication(request: Request) -> Authentication:
    service = request.app.state.authentication
    if service is None:
        raise unavailable()
    return service


_bearer = HTTPBearer(auto_error=False)


def verified_token_subject(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
) -> UUID:
    headers = request.headers.getlist("authorization")
    if not headers:
        raise APIError(401, "AUTH_REQUIRED", "Authentication is required.", challenge="Bearer")
    if credentials is None or len(headers) != 1:
        raise invalid_token()
    return authentication(request).verify_access_token(credentials.credentials.lstrip(" "))


def authenticated_account(
    request: Request, account_id: Annotated[UUID, Depends(verified_token_subject)],
) -> Account:
    return authentication(request).resolve_current_account(account_id)


def _role_guard(role: Literal["player", "venue_manager"]) -> Callable[[Account], Account]:
    def guard(account: Annotated[Account, Depends(authenticated_account)]) -> Account:
        if account.role != role:
            raise role_forbidden()
        return account

    return guard


require_player = _role_guard("player")
require_venue_manager = _role_guard("venue_manager")


def register(
    credentials: Credentials, service: Annotated[Authentication, Depends(authentication)],
) -> Success[Account]:
    return Success[Account](data=service.register(credentials.email, credentials.password))


def login(
    credentials: Credentials, response: Response,
    service: Annotated[Authentication, Depends(authentication)],
) -> Success[LoginSession]:
    session = service.login(credentials.email, credentials.password)
    response.headers["Cache-Control"] = "no-store"
    return Success[LoginSession](data=session)


def me(account: Annotated[Account, Depends(authenticated_account)]) -> Success[Account]:
    return Success[Account](data=account)
