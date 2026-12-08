from typing import Annotated, Generic, TypeVar

from fastapi import Depends, Request, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from app.authentication.passwords import MAX_PASSWORD_LENGTH
from app.authentication.service import Account, Authentication, LoginSession

from .errors import APIError, invalid_token, unavailable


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


def authenticated_account(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
) -> Account:
    headers = request.headers.getlist("authorization")
    if not headers:
        raise APIError(401, "AUTH_REQUIRED", "Authentication is required.", challenge="Bearer")
    if credentials is None or len(headers) != 1:
        raise invalid_token()
    return authentication(request).resolve_account(credentials.credentials.lstrip(" "))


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
