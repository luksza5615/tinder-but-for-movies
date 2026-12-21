"""Check the database revision without changing the schema."""
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

from backend.db import ROOT


def migration_config() -> Config:
    return Config(str(ROOT / "alembic.ini"))


def require_current_schema(engine: Engine) -> None:
    expected = ScriptDirectory.from_config(migration_config()).get_heads()
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_heads()
    if set(current) != set(expected):
        raise RuntimeError(
            f"Database revision {current or 'unversioned'} requires migration to {expected}. "
            "For an existing unversioned database follow README.md before upgrading. "
            "Otherwise run 'uv run alembic upgrade head' with the same DATABASE_URL."
        )
