import os
import re
from dataclasses import dataclass
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PostgresDsn,
    SecretBytes,
    SecretStr,
    StringConstraints,
    ValidationError,
    field_validator,
)


class ConfigurationError(RuntimeError):
    """Startup configuration could not be loaded."""


@dataclass(frozen=True)
class JwtSettings:
    signing_key: SecretBytes
    issuer: str
    audience: str


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    app_env: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = (
        Field(validation_alias="APP_ENV")
    )
    database_url: SecretStr | None = Field(default=None, validation_alias="DATABASE_URL")
    test_database_url: SecretStr | None = Field(
        default=None, validation_alias="TEST_DATABASE_URL"
    )
    jwt_signing_secret: SecretStr | None = Field(default=None, validation_alias="JWT_SIGNING_SECRET")
    jwt_issuer: str | None = Field(default=None, validation_alias="JWT_ISSUER")
    jwt_audience: str | None = Field(default=None, validation_alias="JWT_AUDIENCE")

    @field_validator("database_url", "test_database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None

        try:
            dsn = PostgresDsn(value.get_secret_value())
        except ValidationError:
            raise ValueError("Expected a PostgreSQL URL") from None

        if dsn.scheme != "postgresql+psycopg" or not dsn.path or dsn.path == "/":
            raise ValueError("Expected a postgresql+psycopg URL with a database name")
        return value

    def jwt_settings(self) -> JwtSettings:
        secret = self.jwt_signing_secret.get_secret_value() if self.jwt_signing_secret else ""
        issuer, audience = self.jwt_issuer, self.jwt_audience
        if not re.fullmatch(r"[0-9a-fA-F]{64}", secret):
            raise ConfigurationError("JWT_SIGNING_SECRET must contain 64 hexadecimal characters")
        if not issuer or not issuer.isprintable() or issuer != issuer.strip():
            raise ConfigurationError("JWT_ISSUER must be configured")
        if not audience or not audience.isprintable() or audience != audience.strip():
            raise ConfigurationError("JWT_AUDIENCE must be configured")
        return JwtSettings(SecretBytes(bytes.fromhex(secret)), issuer, audience)


def load_settings() -> Settings:
    """Read LineUp settings from the process environment."""
    variables = (
        "APP_ENV", "DATABASE_URL", "TEST_DATABASE_URL",
        "JWT_SIGNING_SECRET", "JWT_ISSUER", "JWT_AUDIENCE",
    )
    try:
        return Settings.model_validate(
            {name: os.environ[name] for name in variables if name in os.environ}
        )
    except ValidationError as error:
        # Validation errors can contain the original input, including DSN credentials.
        issues = error.errors(include_input=False, include_context=False, include_url=False)
        names = ", ".join(sorted({str(issue["loc"][0]) for issue in issues}))
    raise ConfigurationError(f"Missing or invalid backend settings: {names}")
