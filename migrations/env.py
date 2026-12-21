"""Use the same database configuration as Frame, including for offline SQL."""
from alembic import context

from backend.db import Base, engine


def migrate(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif (connection := context.config.attributes.get("connection")) is not None:
    migrate(connection)
else:
    with engine.connect() as connection:
        # Python's sqlite3 legacy transaction mode does not start a transaction for DDL.
        if connection.dialect.name == "sqlite":
            with connection.begin():
                connection.exec_driver_sql("BEGIN")
                migrate(connection)
        else:
            migrate(connection)
