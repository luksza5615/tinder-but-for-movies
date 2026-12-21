import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from backend.db import Base, database_engine
from backend.schema import migration_config, require_current_schema


def test_upgrade_preserves_legacy_data_and_can_be_reversed(tmp_path, migrate):
    engine = database_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with pytest.raises(RuntimeError, match="unversioned"):
        require_current_schema(engine)
    assert inspect(engine).get_table_names() == []
    migrate(engine, "001")
    with engine.begin() as db:
        db.exec_driver_sql("""
            INSERT INTO catalogue_movies
            (id, title, rating, vote_count, popularity, overview, tagline, director,
             "cast", poster_path, backdrop_path, active, imported_at)
            VALUES (7, 'Film', 8, 12, 4.5, '', '', '', '', '', '', 0, CURRENT_TIMESTAMP)
        """)
        db.exec_driver_sql("INSERT INTO profiles VALUES (1, 'member', '{}')")
        db.exec_driver_sql("INSERT INTO votes VALUES (1, 1, 7, 'like')")
    with pytest.raises(RuntimeError, match="001"):
        require_current_schema(engine)
    migrate(engine)
    migrate(engine)
    require_current_schema(engine)
    with engine.begin() as db:
        assert compare_metadata(MigrationContext.configure(db), Base.metadata) == []
        assert db.exec_driver_sql(
            "SELECT title, active, popularity, title_pl, metadata_checked_at FROM catalogue_movies"
        ).one() == ("Film", 0, 4.5, None, None)
        assert db.exec_driver_sql("SELECT movie_id, action FROM votes").one() == (7, "like")
        config = migration_config()
        config.attributes["connection"] = db
        command.downgrade(config, "001")
        assert "title_pl" not in {c["name"] for c in inspect(db).get_columns("catalogue_movies")}
        assert db.exec_driver_sql("SELECT title FROM catalogue_movies").scalar_one() == "Film"
    engine.dispose()
