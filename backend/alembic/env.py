from alembic import context
from sqlalchemy import Connection

from app.config import load_settings
from app.data_access.database import create_database_engine, metadata


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url="postgresql+psycopg://", target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        migrate(connection)
    else:
        engine = create_database_engine(load_settings().database_url)
        try:
            with engine.connect() as connection:
                migrate(connection)
        finally:
            engine.dispose()
