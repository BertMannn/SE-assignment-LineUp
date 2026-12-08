from secrets import token_hex

import httpx
import pytest

from app.config import ConfigurationError, load_settings
from app.main import app


@pytest.mark.anyio
@pytest.mark.parametrize(
    "name,replacement",
    [
        ("JWT_SIGNING_SECRET", None), ("JWT_SIGNING_SECRET", "invalid"),
        ("JWT_ISSUER", None), ("JWT_AUDIENCE", "   "),
        ("DATABASE_URL", None),
    ],
)
async def test_authentication_fails_closed_and_health_stays_live(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    name: str, replacement: str | None,
) -> None:
    secret = token_hex(32)
    for key, value in {
        "APP_ENV": "test", "JWT_SIGNING_SECRET": secret, "JWT_ISSUER": "lineup.test",
        "JWT_AUDIENCE": "lineup-client.test",
        "DATABASE_URL": "postgresql+psycopg://lineup:unused@db.invalid/lineup",
    }.items():
        monkeypatch.setenv(key, value)
    if replacement is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, replacement)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test.invalid"
        ) as client:
            response = await client.post(
                "/api/v1/auth/login",
                json={"email": "player@example.test", "password": token_hex(16)},
            )
            registration = await client.post(
                "/api/v1/auth/register",
                json={"email": "player@example.test", "password": token_hex(16)},
            )
            unsigned_request = await client.get("/api/v1/me")
            bearer_request = await client.get(
                "/api/v1/me", headers={"Authorization": f"Bearer {token_hex(32)}"},
            )
            health = await client.get("/health")
    for unavailable_response in (response, registration, bearer_request):
        assert unavailable_response.status_code == 503
        assert unavailable_response.json()["error"]["code"] == "TEMPORARILY_UNAVAILABLE"
        assert secret not in unavailable_response.text
    assert unsigned_request.status_code == 401
    assert unsigned_request.json()["error"]["code"] == "AUTH_REQUIRED"
    assert unsigned_request.headers["WWW-Authenticate"] == "Bearer"
    assert health.content == b'{"status":"ok"}'
    assert secret not in response.text + caplog.text


def test_config_errors_redact_invalid_signing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = token_hex(31)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("JWT_SIGNING_SECRET", secret)
    settings = load_settings()
    with pytest.raises(ConfigurationError) as failure:
        settings.jwt_settings()
    assert not (secret in repr(settings) or secret in str(failure.value))
