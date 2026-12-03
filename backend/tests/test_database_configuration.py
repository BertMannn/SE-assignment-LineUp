import pytest
from pydantic import SecretStr

from app.config import ConfigurationError
from app.data_access.database import create_database_engine


def test_database_operations_require_a_url() -> None:
    with pytest.raises(ConfigurationError, match="DATABASE_URL is required"):
        create_database_engine(None)


def test_invalid_database_url_is_redacted() -> None:
    secret = "p204-synthetic-secret"
    with pytest.raises(ConfigurationError, match=r"DATABASE_URL must be a postgresql\+psycopg") as failure:
        create_database_engine(SecretStr(f"invalid:{secret}"))
    assert secret not in str(failure.value)
    assert failure.value.__context__ is None
