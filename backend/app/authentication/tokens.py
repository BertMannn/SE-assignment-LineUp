import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from app.config import JwtSettings


ACCESS_TOKEN_SECONDS = 3600
_ALGORITHM = "HS256"
_COMPACT_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class InvalidToken(ValueError):
    """The token cannot resolve a current account."""


class AccessTokens:
    def __init__(
        self, settings: JwtSettings, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._settings = settings
        self._clock = clock

    def issue(self, account_id: UUID) -> str:
        expiry = self._clock() + timedelta(seconds=ACCESS_TOKEN_SECONDS)
        return jwt.encode(
            {"sub": str(account_id), "iss": self._settings.issuer,
             "aud": self._settings.audience, "exp": int(expiry.timestamp())},
            self._settings.signing_key.get_secret_value(),
            algorithm=_ALGORITHM,
        )

    def verify(self, token: str) -> UUID:
        if not _COMPACT_JWT.fullmatch(token):
            raise InvalidToken("Invalid access token")
        try:
            claims = jwt.decode(
                token, self._settings.signing_key.get_secret_value(),
                algorithms=[_ALGORITHM], issuer=self._settings.issuer,
                audience=self._settings.audience,
                # Check expiry against the same injected UTC clock used for issuance.
                options={"require": ["sub", "iss", "aud", "exp"], "strict_aud": True,
                         "verify_exp": False},
            )
            expiry = claims["exp"]
            if type(expiry) is int and expiry > self._clock().timestamp():
                subject = claims["sub"]
                account_id = UUID(subject)
                if str(account_id) == subject:
                    return account_id
        except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError, RecursionError):
            pass
        raise InvalidToken("Invalid access token")
