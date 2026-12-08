import json
from datetime import UTC, datetime
from secrets import token_bytes
from uuid import uuid4

import jwt
import pytest
from pydantic import SecretBytes

from app.authentication.tokens import ACCESS_TOKEN_SECONDS, AccessTokens, InvalidToken
from app.config import JwtSettings


NOW = datetime(2030, 1, 1, tzinfo=UTC)
EXPIRY = int(NOW.timestamp()) + ACCESS_TOKEN_SECONDS


@pytest.fixture
def settings() -> JwtSettings:
    return JwtSettings(SecretBytes(token_bytes(32)), "issuer.test", "client.test")


def test_issued_token_contains_only_required_claims_and_is_valid(settings: JwtSettings) -> None:
    tokens = AccessTokens(settings, clock=lambda: NOW)
    account_id = uuid4()
    token = tokens.issue(account_id)
    assert tokens.verify(token) == account_id
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims == {
        "sub": str(account_id), "iss": settings.issuer, "aud": settings.audience, "exp": EXPIRY,
    }


@pytest.mark.parametrize(
    "claim,value",
    [
        ("exp", int(NOW.timestamp()) - 1), ("exp", int(NOW.timestamp())),
        ("exp", str(EXPIRY)), ("exp", float(EXPIRY)), ("exp", True), ("exp", None),
        ("exp", float("inf")), ("exp", float("-inf")), ("exp", float("nan")),
        ("iss", "wrong-issuer"), ("iss", []), ("aud", "wrong-client"), ("aud", ["client.test"]),
        ("sub", "not-a-uuid"), ("sub", 123),
        ("sub", "12345678123412341234123456789abc"),
        ("sub", "12345678-1234-1234-1234-123456789ABC"),
    ],
)
def test_rejects_invalid_claims(settings: JwtSettings, claim: str, value: object) -> None:
    claims = {"sub": str(uuid4()), "iss": settings.issuer, "aud": settings.audience, "exp": EXPIRY}
    claims[claim] = value
    # Sign the input as JSON bytes so issuance does not validate the test claim first.
    token = jwt.PyJWS().encode(
        json.dumps(claims).encode(), settings.signing_key.get_secret_value(), algorithm="HS256"
    )
    with pytest.raises(InvalidToken, match="Invalid access token"):
        AccessTokens(settings, clock=lambda: NOW).verify(token)


@pytest.mark.parametrize("required", ["sub", "iss", "aud", "exp"])
def test_rejects_missing_claim(settings: JwtSettings, required: str) -> None:
    claims = {"sub": str(uuid4()), "iss": settings.issuer, "aud": settings.audience, "exp": EXPIRY}
    del claims[required]
    token = jwt.encode(claims, settings.signing_key.get_secret_value(), algorithm="HS256")
    with pytest.raises(InvalidToken):
        AccessTokens(settings, clock=lambda: NOW).verify(token)


@pytest.mark.parametrize("algorithm", ["HS256", "HS384", "none"])
def test_rejects_wrong_key_or_algorithm(settings: JwtSettings, algorithm: str) -> None:
    if algorithm == "HS384":
        settings = JwtSettings(SecretBytes(token_bytes(48)), settings.issuer, settings.audience)
    claims = {"sub": str(uuid4()), "iss": settings.issuer, "aud": settings.audience, "exp": EXPIRY}
    key = token_bytes(32) if algorithm == "HS256" else settings.signing_key.get_secret_value()
    token = jwt.encode(claims, None if algorithm == "none" else key, algorithm=algorithm)
    with pytest.raises(InvalidToken):
        AccessTokens(settings, clock=lambda: NOW).verify(token)


@pytest.mark.parametrize("token", ["", "broken", "a.b.c", "e30.e30.e30", "abc.def.ghi extra"])
def test_rejects_malformed_token(settings: JwtSettings, token: str) -> None:
    with pytest.raises(InvalidToken):
        AccessTokens(settings, clock=lambda: NOW).verify(token)
