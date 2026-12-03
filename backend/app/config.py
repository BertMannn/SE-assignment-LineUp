import os
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PostgresDsn,
    SecretStr,
    StringConstraints,
    ValidationError,
    field_validator,
)


class ConfigurationError(RuntimeError):
    """Startup configuration could not be loaded."""


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    app_env: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = (
        Field(validation_alias="APP_ENV")
    )
    database_url: SecretStr | None = Field(default=None, validation_alias="DATABASE_URL")
    test_database_url: SecretStr | None = Field(
        default=None, validation_alias="TEST_DATABASE_URL"
    )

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


def load_settings() -> Settings:
    """Read LineUp settings from the process environment."""
    variables = ("APP_ENV", "DATABASE_URL", "TEST_DATABASE_URL")
    try:
        return Settings.model_validate(
            {name: os.environ[name] for name in variables if name in os.environ}
        )
    except ValidationError as error:
        # Validation errors can contain the original input, including DSN credentials.
        issues = error.errors(include_input=False, include_context=False, include_url=False)
        names = ", ".join(sorted({str(issue["loc"][0]) for issue in issues}))
    raise ConfigurationError(f"Missing or invalid backend settings: {names}")
