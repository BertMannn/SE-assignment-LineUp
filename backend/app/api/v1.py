from fastapi import APIRouter, Depends

from .activity import activity_details, discover_activities, publish_activity, venue_activities
from .authentication import Success, login, me, register, require_player
from .enrollment import EnrollmentResponse, cancel_enrollment, enrollment_detail, enrollment_history, join_activity
from .errors import ErrorResponse, VersionedRoute
from .notifications import notifications
from .payment import list_payment_methods, register_payment_method
from .venue import me_venue


router = APIRouter(
    prefix="/api/v1", route_class=VersionedRoute,
    responses={500: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
router.post(
    "/auth/register", status_code=201,
    responses={400: {"model": ErrorResponse}, 409: {"model": ErrorResponse},
               422: {"model": ErrorResponse}},
)(register)
router.post(
    "/auth/login",
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse},
               422: {"model": ErrorResponse}},
)(login)
router.get("/me", responses={401: {"model": ErrorResponse}})(me)
router.get("/me/venue", responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}})(me_venue)
protected_errors = {
    401: {
        "model": ErrorResponse,
        "headers": {"WWW-Authenticate": {"schema": {"type": "string"}}},
    },
    403: {"model": ErrorResponse},
}
router.get("/me/payment-methods", responses=protected_errors)(list_payment_methods)
router.post(
    "/me/payment-methods", status_code=201,
    responses={**protected_errors, 400: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)(register_payment_method)
discovery_errors = {**protected_errors, 422: {"model": ErrorResponse}}
router.get("/me/venue/activities", responses=protected_errors)(venue_activities)
router.get(
    "/activities", dependencies=[Depends(require_player)], responses=discovery_errors,
)(discover_activities)
router.get(
    "/activities/{activity_id}", dependencies=[Depends(require_player)],
    responses={**discovery_errors, 404: {"model": ErrorResponse}},
)(activity_details)
router.post(
    "/activities", status_code=201,
    responses={
        **protected_errors,
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
    },
)(publish_activity)
router.put(
    "/activities/{activity_id}/enrollments/{enrollment_id}", status_code=201,
    responses={
        **protected_errors,
        200: {"model": Success[EnrollmentResponse], "description": "Matching enrollment redelivery"},
        201: {"headers": {"Location": {"schema": {"type": "string"}}}},
        400: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
        409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
    },
)(join_activity)
router.get("/me/enrollments", responses=protected_errors)(enrollment_history)
router.get("/me/notifications", responses=protected_errors)(notifications)
router.get(
    "/me/enrollments/{enrollment_id}", responses={**discovery_errors, 404: {"model": ErrorResponse}},
)(enrollment_detail)
router.post(
    "/me/enrollments/{enrollment_id}/cancellation",
    responses={
        **protected_errors, 400: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
        409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
    },
)(cancel_enrollment)
