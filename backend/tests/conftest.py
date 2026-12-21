"""Build test schemas with the same revision chain used in deployment."""
import pytest
from alembic import command

from backend.schema import migration_config


@pytest.fixture
def migrate():
    def upgrade(engine, revision="head"):
        config = migration_config()
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, revision)
    return upgrade
