import os

import pytest
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import CheckConstraint, Engine, Table, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings
from app.data_access.database import DatabaseConnectionError
from app.data_access.disposable import UnsafeTestDatabase, create_test_engine
from app.data_access.models import Base


pytestmark = pytest.mark.postgres


def test_connection_and_isolation(postgres_engine: Engine) -> None:
    with postgres_engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1
        assert connection.get_isolation_level() == "READ COMMITTED"
    assert connection.closed


def test_commit_and_connection_cleanup(
    postgres_sessions: sessionmaker[Session], probe_table: Table
) -> None:
    with postgres_sessions() as session:
        with session.begin():
            connection = session.connection()
            session.execute(probe_table.insert().values(id=1))
    assert connection.closed
    with postgres_sessions() as reader:
        assert reader.scalar(select(probe_table.c.id)) == 1


def test_rollback_and_connection_cleanup(
    postgres_sessions: sessionmaker[Session], probe_table: Table
) -> None:
    with pytest.raises(RuntimeError, match="abort transaction"):
        with postgres_sessions() as session, session.begin():
            connection = session.connection()
            session.execute(probe_table.insert().values(id=1))
            raise RuntimeError("abort transaction")
    assert connection.closed
    with postgres_sessions() as reader:
        assert reader.scalar(select(func.count()).select_from(probe_table)) == 0


def test_failed_commit_rolls_back_and_releases_connection(
    postgres_sessions: sessionmaker[Session], probe_table: Table
) -> None:
    count_rows = select(func.count()).select_from(probe_table)
    with pytest.raises(IntegrityError, match="duplicate key"):
        with postgres_sessions() as session, session.begin():
            connection = session.connection()
            session.execute(probe_table.insert(), [{"id": 1}, {"id": 1}])
            # The deferred constraint allows both writes and fails at commit.
            assert session.scalar(count_rows) == 2
    assert connection.closed
    with postgres_sessions() as reader:
        assert reader.scalar(count_rows) == 0


def test_independent_sessions_isolate_uncommitted_writes(
    postgres_sessions: sessionmaker[Session], probe_table: Table
) -> None:
    with postgres_sessions() as writer, postgres_sessions() as reader:
        with reader.begin():
            with writer.begin():
                assert writer.scalar(text("SELECT pg_backend_pid()")) != reader.scalar(
                    text("SELECT pg_backend_pid()")
                )
                writer.execute(probe_table.insert().values(id=1))
                assert reader.scalar(select(probe_table.c.id)) is None
            assert reader.scalar(select(probe_table.c.id)) == 1


def test_test_database_never_falls_back_to_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.delenv("TEST_DATABASE_URL")
    with pytest.raises(UnsafeTestDatabase, match="TEST_DATABASE_URL is required"):
        create_test_engine(load_settings(), os.environ["LINEUP_TEST_DB_TOKEN"])


def test_refuses_missing_test_database_token() -> None:
    with pytest.raises(UnsafeTestDatabase, match="LINEUP_TEST_DB_TOKEN"):
        create_test_engine(load_settings(), None)


def test_refuses_mismatched_test_database_token() -> None:
    token = os.environ["LINEUP_TEST_DB_TOKEN"]
    wrong_token = ("0" if token[0] != "0" else "1") + token[1:]
    engine = create_test_engine(load_settings(), wrong_token)
    try:
        with pytest.raises(UnsafeTestDatabase, match="did not reach an authorized"):
            engine.connect()
    finally:
        engine.dispose()


def test_refuses_development_target_without_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(database="postgres")
    monkeypatch.setenv("TEST_DATABASE_URL", url.render_as_string(hide_password=False))
    engine = create_test_engine(load_settings(), os.environ["LINEUP_TEST_DB_TOKEN"])
    try:
        with pytest.raises(UnsafeTestDatabase, match="did not reach an authorized"):
            engine.connect()
    finally:
        engine.dispose()


def test_refuses_same_database_reached_using_another_url(
    postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with postgres_engine.connect() as connection:
        server_address = connection.scalar(text("SELECT host(inet_server_addr())"))
    alias = make_url(os.environ["TEST_DATABASE_URL"]).set(
        host=server_address, query={"application_name": "development"}
    )
    monkeypatch.setenv("DATABASE_URL", alias.render_as_string(hide_password=False))
    with pytest.raises(UnsafeTestDatabase, match="DATABASE_URL is a separate database"):
        create_test_engine(load_settings(), os.environ["LINEUP_TEST_DB_TOKEN"])


def test_refuses_unverifiable_development_target(monkeypatch: pytest.MonkeyPatch) -> None:
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(password="p204-synthetic-rejected-password")
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    with pytest.raises(UnsafeTestDatabase, match="DATABASE_URL is a separate database"):
        create_test_engine(load_settings(), os.environ["LINEUP_TEST_DB_TOKEN"])


def test_connection_failure_hides_the_credentials(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    password = "p204-synthetic-rejected-password"
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(password=password)
    monkeypatch.setenv("TEST_DATABASE_URL", url.render_as_string(hide_password=False))
    settings = load_settings()
    assert isinstance(settings.test_database_url, SecretStr)
    engine = create_test_engine(settings, os.environ["LINEUP_TEST_DB_TOKEN"])
    try:
        with caplog.at_level("INFO"), pytest.raises(
            DatabaseConnectionError, match="TEST_DATABASE_URL"
        ) as failure:
            engine.connect()
        assert password not in str(failure.value)
        assert password not in repr(engine.url)
        assert password not in caplog.text
        assert failure.value.__cause__ is None
        assert failure.value.__context__ is None
    finally:
        engine.dispose()


def test_alembic_upgrade_to_head_on_fresh_database(
    postgres_engine: Engine, alembic_config: Config
) -> None:
    revisions = ScriptDirectory.from_config(alembic_config)
    assert revisions.get_heads() == ["0001_identity_venue"]
    expected_tables = {"alembic_version", "courts", "users", "venues"}
    with postgres_engine.begin() as connection:
        assert inspect(connection).get_table_names() == []
        transaction = connection.get_transaction()
        assert transaction is not None
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, "head")
        assert connection.get_transaction() is transaction and transaction.is_active
        assert MigrationContext.configure(connection).get_current_heads() == ("0001_identity_venue",)
        assert set(inspect(connection).get_table_names()) == expected_tables

        command.upgrade(alembic_config, "head")
        assert set(inspect(connection).get_table_names()) == expected_tables
        command.downgrade(alembic_config, "base")
        assert MigrationContext.configure(connection).get_current_heads() == ()
        assert inspect(connection).get_table_names() == ["alembic_version"]
        command.upgrade(alembic_config, "head")
        assert MigrationContext.configure(connection).get_current_heads() == ("0001_identity_venue",)
        assert set(inspect(connection).get_table_names()) == expected_tables
        assert connection.get_transaction() is transaction and transaction.is_active
        transaction.rollback()
    with postgres_engine.connect() as connection:
        assert inspect(connection).get_table_names() == []


def test_product_migration_matches_metadata(
    migrated_database: Engine, alembic_config: Config
) -> None:
    with migrated_database.connect() as connection:
        alembic_config.attributes["connection"] = connection
        command.check(alembic_config)
        inspector = inspect(connection)
        for table in Base.metadata.sorted_tables:
            assert {check["name"] for check in inspector.get_check_constraints(table.name)} == {
                check.name for check in table.constraints if isinstance(check, CheckConstraint)
            }
        assert [
            (index["name"], index["column_names"], index["unique"])
            for index in inspector.get_indexes("courts")
        ] == [("ix_courts_venue_id", ["venue_id"], False)]


def test_btree_gist_is_available(postgres_engine: Engine) -> None:
    with postgres_engine.connect() as connection:
        extension = connection.execute(
            text(
                "SELECT default_version, installed_version FROM pg_available_extensions "
                "WHERE name = 'btree_gist'"
            )
        ).one()
        assert extension.default_version
        assert extension.installed_version is None
