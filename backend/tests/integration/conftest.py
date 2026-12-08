import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Column, Engine, Integer, MetaData, PrimaryKeyConstraint, Table, inspect
from sqlalchemy.orm import Session, sessionmaker

from app import main
from app.config import load_settings
from app.data_access.database import create_session_factory
from app.data_access.disposable import create_test_engine


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    engine = create_test_engine(load_settings(), os.environ.get("LINEUP_TEST_DB_TOKEN"))
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def postgres_sessions(postgres_engine: Engine) -> sessionmaker[Session]:
    return create_session_factory(postgres_engine)


@pytest.fixture
def alembic_config() -> Config:
    return Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))


@pytest.fixture
def migrated_database(postgres_engine: Engine, alembic_config: Config) -> Iterator[Engine]:
    # Commit the schema so tests can exercise real commits from independent sessions.
    with postgres_engine.begin() as connection:
        assert inspect(connection).get_table_names() == []
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, "head")
    try:
        yield postgres_engine
    finally:
        with postgres_engine.begin() as connection:
            alembic_config.attributes["connection"] = connection
            command.downgrade(alembic_config, "base")
            connection.exec_driver_sql("DROP TABLE alembic_version")


@pytest.fixture
async def client(
    migrated_database: Engine, monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[httpx.AsyncClient]:
    # Keep the application lifespan and only substitute the engine with a verified test target.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("JWT_SIGNING_SECRET", token_hex(32))
    monkeypatch.setenv("JWT_ISSUER", "lineup.test")
    monkeypatch.setenv("JWT_AUDIENCE", "lineup-mobile.test")
    monkeypatch.setattr(main, "create_database_engine", lambda _url: migrated_database)
    async with main.app.router.lifespan_context(main.app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test.invalid",
        ) as api:
            yield api


@pytest.fixture
def probe_table(postgres_engine: Engine) -> Iterator[Table]:
    table = Table(
        f"p204_probe_{uuid4().hex}",
        MetaData(),
        Column("id", Integer),
        PrimaryKeyConstraint("id", deferrable=True, initially="DEFERRED"),
    )
    with postgres_engine.begin() as connection:
        table.create(connection)
    try:
        yield table
    finally:
        with postgres_engine.begin() as connection:
            table.drop(connection)
