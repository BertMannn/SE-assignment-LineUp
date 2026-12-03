import re

import psycopg
from sqlalchemy import Engine, event
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.data_access.database import DatabaseConnectionError, create_database_engine


class UnsafeTestDatabase(RuntimeError):
    """The database could not be verified as disposable."""


DATABASE_MARKER = """
SELECT pg_catalog.shobj_description(oid, 'pg_database')
FROM pg_catalog.pg_database
WHERE datname = pg_catalog.current_database()
"""


def create_test_engine(settings: Settings, token: str | None) -> Engine:
    if settings.test_database_url is None:
        raise UnsafeTestDatabase("TEST_DATABASE_URL is required for PostgreSQL tests")
    if token is None or re.fullmatch(r"[a-f0-9]{32}", token) is None:
        raise UnsafeTestDatabase("A valid LINEUP_TEST_DB_TOKEN is required")
    expected_marker = f"lineup-test:{token}"

    if settings.database_url is not None:
        development = create_database_engine(settings.database_url)
        verified_separate = False
        try:
            with development.connect() as connection:
                connection.execution_options(postgresql_readonly=True)
                marker = connection.exec_driver_sql(DATABASE_MARKER).scalar_one()
                verified_separate = marker != expected_marker
        except (DatabaseConnectionError, SQLAlchemyError):
            pass
        finally:
            development.dispose()
        if not verified_separate:
            raise UnsafeTestDatabase("Could not establish that DATABASE_URL is a separate database")

    engine = create_database_engine(settings.test_database_url, setting_name="TEST_DATABASE_URL")

    @event.listens_for(engine, "checkout")
    def authorize(connection, record, _proxy):
        try:
            with connection.cursor() as cursor:
                cursor.execute(DATABASE_MARKER)
                marker_row = cursor.fetchone()
            connection.rollback()
        except psycopg.Error:
            marker_row = None

        # Inspect the database actually reached, including after pool reconnects.
        if marker_row != (expected_marker,) or connection.info.server_version // 10000 != 18:
            record.invalidate()
            raise UnsafeTestDatabase(
                "TEST_DATABASE_URL did not reach an authorized PostgreSQL 18 database"
            )

    return engine
