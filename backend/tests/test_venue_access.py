from contextlib import nullcontext
from uuid import uuid4

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from app.api.authentication import require_player, require_venue_manager
from app.api.errors import APIError, VersionedRoute
from app.authentication.service import Account
from app.main import app
from app.venue import service


@pytest.mark.parametrize("role,guard", [
    ("player", require_player), ("venue_manager", require_venue_manager),
])
def test_role_guard_passes_its_role(role, guard) -> None:
    account = Account(uuid4(), "actor@example.test", role, None if role == "player" else uuid4())
    assert guard(account) is account


@pytest.mark.parametrize("role,guard", [
    ("player", require_venue_manager), ("venue_manager", require_player),
])
def test_role_guard_rejects_an_incompatible_role(role, guard) -> None:
    account = Account(uuid4(), "actor@example.test", role, None if role == "player" else uuid4())
    with pytest.raises(APIError) as failure:
        guard(account)
    assert (failure.value.status, failure.value.code, failure.value.challenge) == (
        403, "ROLE_FORBIDDEN", None,
    )


def test_missing_or_unresolvable_assignment_is_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    # Both impossible schema states project as a manager without a joined venue.
    monkeypatch.setattr(service, "find_account_facilities", lambda *args, **kwargs: [
        ("venue_manager", None, None),
    ])
    with pytest.raises(service.VenueAccessDenied):
        service.VenueAccess(nullcontext).select_venue(uuid4())
    with pytest.raises(service.VenueAccessDenied):
        service.resolve_authorized_court(None, uuid4(), uuid4())


def test_production_openapi_describes_venue_selection_and_excludes_test_routes() -> None:
    schema = app.openapi()
    assert all("/test-role-guards/" not in path for path in schema["paths"])
    operation = schema["paths"]["/api/v1/me/venue"]["get"]
    assert operation["security"] == [{"HTTPBearer": []}]
    assert "parameters" not in operation and "requestBody" not in operation
    assert set(operation["responses"]) == {"200", "401", "403", "500", "503"}
    schemas = schema["components"]["schemas"]
    response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    envelope = schemas[response_schema["$ref"].rsplit("/", 1)[-1]]
    assert set(envelope["properties"]) == {"data"}
    selection = schemas[envelope["properties"]["data"]["$ref"].rsplit("/", 1)[-1]]
    assert set(selection["properties"]) == {"venue", "supported_sports", "courts"}


@pytest.mark.anyio
async def test_court_error_maps_to_the_public_404() -> None:
    probe_app = FastAPI()
    router = APIRouter(route_class=VersionedRoute)

    @router.get("/test-court-lookup")
    def probe() -> None:
        raise service.CourtNotFound("Internal court details")

    probe_app.include_router(router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=probe_app), base_url="http://test.invalid",
    ) as client:
        response = await client.get("/test-court-lookup")
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "COURT_NOT_FOUND", "message": "Court not found."}}
    assert "/test-court-lookup" not in app.openapi()["paths"]
