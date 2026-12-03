import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import Column, Engine, Integer, MetaData, PrimaryKeyConstraint, Table
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings
from app.data_access.database import create_session_factory

from .postgres import create_test_engine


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
