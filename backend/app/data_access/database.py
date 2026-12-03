import psycopg
from pydantic import SecretStr
from sqlalchemy import Engine, MetaData, create_engine, event
from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

from app.config import ConfigurationError


metadata = MetaData()


class DatabaseConnectionError(RuntimeError):
    """The configured PostgreSQL connection could not be opened."""


def create_database_engine(
    database_url: SecretStr | None, *, setting_name: str = "DATABASE_URL"
) -> Engine:
    """Configure a synchronous engine without opening a connection."""
    if database_url is None:
        raise ConfigurationError(f"{setting_name} is required for database access")

    try:
        url = make_url(database_url.get_secret_value())
        if url.drivername != "postgresql+psycopg" or not url.database:
            raise ValueError
        _, connect_args = PGDialect_psycopg().create_connect_args(url)
    except (ArgumentError, TypeError, ValueError):
        connect_args = None

    if connect_args is None:
        raise ConfigurationError(f"{setting_name} must be a postgresql+psycopg database URL")

    # Keep credentials and connection options out of the engine URL and its repr.
    engine = create_engine(
        "postgresql+psycopg://",
        connect_args=connect_args,
        isolation_level="READ COMMITTED",
        hide_parameters=True,
    )

    @event.listens_for(engine, "do_connect")
    def connect(dialect, _record, args, params):
        try:
            return dialect.connect(*args, **params)
        except (psycopg.Error, TypeError, ValueError):
            pass
        raise DatabaseConnectionError(f"Could not connect using {setting_name}")

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create independent sessions. The coordinating caller owns each transaction."""
    return sessionmaker(bind=engine)
