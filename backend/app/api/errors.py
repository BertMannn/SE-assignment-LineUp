import logging
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy.exc import DisconnectionError, OperationalError, TimeoutError
from starlette.exceptions import HTTPException

from app.activity.schedule import ActivityValidationError
from app.activity.service import ActivityNotFound
from app.authentication.passwords import InvalidPassword
from app.authentication.service import EmailAlreadyRegistered, InvalidCredentials, InvalidEmail
from app.authentication.tokens import InvalidToken
from app.data_access.database import DatabaseConnectionError
from app.enrollment.service import EnrollmentRejected
from app.modules.payment import MethodRegistrationUnavailable, PaymentAccountNotFound, PaymentRoleForbidden
from app.modules.publication import CourtTimeConflict
from app.venue.service import CourtNotFound, VenueAccessDenied, VenueAccountNotFound, VenueRoleForbidden


_logger = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class APIError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, fields: dict[str, str] | None = None,
        challenge: str | None = None,
    ) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.challenge = challenge

    def response(self) -> JSONResponse:
        error = ErrorBody(code=self.code, message=self.message, fields=self.fields)
        headers = {"WWW-Authenticate": self.challenge} if self.challenge else None
        return JSONResponse(
            ErrorResponse(error=error).model_dump(exclude_none=True),
            status_code=self.status, headers=headers,
        )


def validation_error(fields: dict[str, str] | None = None) -> APIError:
    return APIError(422, "VALIDATION_ERROR", "Check the request input.", fields=fields or None)


def unavailable() -> APIError:
    return APIError(503, "TEMPORARILY_UNAVAILABLE", "The service is temporarily unavailable.")


def invalid_token() -> APIError:
    return APIError(
        401, "INVALID_TOKEN", "The access token is invalid.", challenge='Bearer error="invalid_token"'
    )


def role_forbidden() -> APIError:
    return APIError(403, "ROLE_FORBIDDEN", "Your account role cannot access this operation.")


def malformed_json() -> APIError:
    return APIError(400, "MALFORMED_JSON", "The request body is not valid JSON.")


def internal_error() -> APIError:
    _logger.error("An unexpected error occurred while handling a versioned API request.")
    return APIError(500, "INTERNAL_ERROR", "An unexpected error occurred.")


_ENROLLMENT_ERRORS = {
    "ACTIVITY_NOT_FOUND": (404, "Activity not found."),
    "PAYMENT_METHOD_NOT_FOUND": (404, "Payment method not found."),
    "ENROLLMENT_NOT_FOUND": (404, "Enrollment not found."),
    "ENROLLMENT_ID_CONFLICT": (409, "That enrollment ID is already in use."),
    "ALREADY_ENROLLED": (409, "You already hold a place in this activity."),
    "ACTIVITY_FULL": (409, "This activity is full."),
    "ENROLLMENT_CLOSED": (409, "Enrollment for this activity is closed."),
    "ACTIVITY_PAYMENT_PROCESSING": (409, "This activity is processing its initial payments."),
    "ACTIVITY_CANCELLED": (409, "This activity has been cancelled."),
    "CANCELLATION_DEADLINE_PASSED": (409, "The cancellation deadline has passed."),
    "ENROLLMENT_NOT_CANCELLABLE": (409, "This enrollment cannot be cancelled."),
}


def _enrollment_error(error: EnrollmentRejected) -> APIError:
    if error.code == "INVALID_TOKEN":
        return invalid_token()
    if error.code == "ROLE_FORBIDDEN":
        return role_forbidden()
    if error.code == "VALIDATION_ERROR":
        return validation_error()
    status, message = _ENROLLMENT_ERRORS[error.code]
    return APIError(status, error.code, message)


class VersionedRoute(APIRoute):
    """Translate versioned request failures without serializing inputs or exceptions."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()
        body_type = self.body_field.field_info.annotation if self.body_field else None
        public_fields = (
            body_type.model_fields
            if isinstance(body_type, type) and issubclass(body_type, BaseModel)
            else {}
        )

        async def route(request: Request) -> Response:
            try:
                return await handler(request)
            except APIError as error:
                return error.response()
            except EnrollmentRejected as error:
                return _enrollment_error(error).response()
            except RequestValidationError as error:
                if any(issue["type"] == "json_invalid" for issue in error.errors()):
                    return malformed_json().response()
                fields = {
                    field: "Enter a valid value."
                    for issue in error.errors()
                    if issue["type"] != "extra_forbidden"
                    and len(issue["loc"]) > 1 and issue["loc"][0] == "body"
                    and (field := issue["loc"][1]) in public_fields
                }
                return validation_error(fields).response()
            except HTTPException as error:
                if error.status_code == 400:
                    return malformed_json().response()
                return internal_error().response()
            except InvalidEmail:
                return validation_error({"email": "Enter a valid email address."}).response()
            except InvalidPassword:
                return validation_error({"password": "Enter a valid password."}).response()
            except EmailAlreadyRegistered:
                return APIError(409, "EMAIL_ALREADY_REGISTERED", "That email is already registered.").response()
            except InvalidCredentials:
                return APIError(401, "INVALID_CREDENTIALS", "Email or password is incorrect.").response()
            except (InvalidToken, VenueAccountNotFound, PaymentAccountNotFound):
                return invalid_token().response()
            except (VenueRoleForbidden, PaymentRoleForbidden):
                return role_forbidden().response()
            except VenueAccessDenied:
                return APIError(403, "VENUE_ACCESS_DENIED", "No authorized venue is available.").response()
            except CourtNotFound:
                return APIError(404, "COURT_NOT_FOUND", "Court not found.").response()
            except ActivityNotFound:
                return APIError(404, "ACTIVITY_NOT_FOUND", "Activity not found.").response()
            except CourtTimeConflict:
                return APIError(
                    409, "COURT_TIME_CONFLICT", "This court already has an activity in that time slot."
                ).response()
            except ActivityValidationError as error:
                return validation_error({error.field: str(error)}).response()
            except MethodRegistrationUnavailable:
                return APIError(
                    503, "SIMULATOR_UNAVAILABLE", "The payment simulator is temporarily unavailable.",
                ).response()
            except (DatabaseConnectionError, DisconnectionError, OperationalError, TimeoutError):
                return unavailable().response()
            except Exception:
                return internal_error().response()

        return route
