from datetime import datetime
from uuid import uuid4

from app.activity.service import ActivityAvailability, ActivityDetails, ActivitySchedule
from app.api.activity import activity_response
from app.main import app
from app.venue.service import CourtSummary, VenueSummary


def test_activity_response_normalizes_aware_times_and_preserves_independent_states() -> None:
    activity_id, venue_id, court_id = uuid4(), uuid4(), uuid4()
    deadline = datetime.fromisoformat("2099-01-15T10:00:00-03:00")
    start = datetime.fromisoformat("2099-01-15T15:00:00+01:00")
    end = datetime.fromisoformat("2099-01-15T16:00:00+01:00")
    details = ActivityDetails(
        id=activity_id, venue=VenueSummary(venue_id, "Harbor", "Odense"),
        court=CourtSummary(court_id, "Hall A", "court"),
        schedule=ActivitySchedule("badminton", start, end, deadline, start, 1, 2, 5250),
        confirmation_status="payment_processing", availability=ActivityAvailability(2, 0, "closed"),
    )

    response = activity_response(details).model_dump(mode="json")

    assert response["id"] == str(activity_id)
    assert response["starts_at"] == "2099-01-15T14:00:00Z"
    assert response["ends_at"] == "2099-01-15T15:00:00Z"
    assert response["enrollment_deadline_at"] == "2099-01-15T13:00:00Z"
    assert response["cancellation_deadline_at"] == "2099-01-15T14:00:00Z"
    assert response["confirmation_status"] == "payment_processing"
    assert response["enrollment_availability"] == "closed"
    assert response["participant_count"] == 2
    assert response["remaining_capacity"] == 0
    assert response["price_minor"] == 5250 and response["currency"] == "DKK"


def test_openapi_documents_discovery_authentication_validation_and_public_dto() -> None:
    schema = app.openapi()
    listing = schema["paths"]["/api/v1/activities"]["get"]
    detail = schema["paths"]["/api/v1/activities/{activity_id}"]["get"]
    for operation in (listing, detail):
        assert operation["security"] == [{"HTTPBearer": []}]
        assert "WWW-Authenticate" in operation["responses"]["401"]["headers"]
        assert set(operation["responses"]) >= {"200", "401", "403", "422"}

    filters = {parameter["name"]: parameter for parameter in listing["parameters"]}
    assert set(filters) == {"sport", "location", "date"}
    assert all(parameter["in"] == "query" and not parameter["required"] for parameter in filters.values())
    sport = filters["sport"]
    assert any(branch.get("pattern") == "^[a-z0-9]+(?:-[a-z0-9]+)*$" for branch in sport["schema"]["anyOf"])
    assert any(branch.get("type") == "string" for branch in filters["location"]["schema"]["anyOf"])
    assert any(
        branch.get("type") == "string" and branch.get("format") == "date"
        for branch in filters["date"]["schema"]["anyOf"]
    )
    activity_id, = detail["parameters"]
    assert (activity_id["name"], activity_id["in"], activity_id["required"]) == ("activity_id", "path", True)
    assert activity_id["schema"]["format"] == "uuid"
    assert "404" in detail["responses"]

    def data_schema(operation):
        envelope = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        return schema["components"]["schemas"][envelope.rsplit("/", 1)[-1]]["properties"]["data"]

    dto = {"$ref": "#/components/schemas/ActivityResponse"}
    assert data_schema(detail) == dto
    result = data_schema(listing)
    assert result["type"] == "array" and result["items"] == dto
