from datetime import datetime, timezone
import os
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest
from sqlalchemy.orm import Session

from backend.db import CatalogueMovie, DiscoveredMovie, Genre, MovieGenre, database_engine
from backend.enrichment import refresh_rows
from backend.tmdb import Market, Metadata, Platform, TranslationData
from scripts.export_catalogue import export_catalogue


TITLE = "L'été d'O'Brien"
OVERVIEW = "Line 1\nLine 2 \\ 100% — Zażółć gęślą jaźń"


@pytest.fixture
def local_catalogue(tmp_path, migrate):
    source = tmp_path / "source.db"
    engine = database_engine(f"sqlite:///{source}")
    migrate(engine)
    with Session(engine) as db, db.begin():
        db.add(DiscoveredMovie(id=3, card={"title": "Private search result"}))
        db.add(Genre(id=18, name="Drama"))
        for key in (1, 2):
            db.add(CatalogueMovie(
                id=key, title=TITLE if key == 1 else "Retired movie", active=key == 1,
                release_date=None, runtime=None, rating=8.5, vote_count=10, popularity=7.1,
                overview=OVERVIEW, director="", cast="Actor", tagline="", poster_path="", backdrop_path="",
                imported_at=datetime(2026, 12, 16, 8, 30, tzinfo=timezone.utc),
            ))
        db.flush()
        platform = Platform(provider_id=5, provider_name="Platform")
        refresh_rows(db, {key: Metadata(
            checked_at=datetime(2026, 12, 16, tzinfo=timezone.utc), popularity=7.1,
            market=Market(rent=[platform], buy=[platform]), origins=["PL", "DE"],
            polish=TranslationData(title="Polski" if key == 1 else "Hidden"),
        ) for key in (1, 2)})
        db.add_all(MovieGenre(movie_id=key, genre_id=18, position=0) for key in (1, 2))
    engine.dispose()
    return source


def test_export_only_includes_active_catalogue(local_catalogue, tmp_path):
    target = tmp_path / "exports" / "frame.sql"
    before = local_catalogue.read_bytes()
    assert export_catalogue(local_catalogue, target) == (1, 1, 1)
    script = target.read_text(encoding="utf-8")
    assert "L''été d''O''Brien" in script
    assert "Private search result" not in script and "Retired movie" not in script
    assert "profiles" not in script and "votes" not in script and "vote_events" not in script
    assert "Polski" in script and "Hidden" not in script
    assert "Platform" in script and "incoming_catalogue_movie_vod_offers" in script
    assert local_catalogue.read_bytes() == before
    with pytest.raises(ValueError):
        export_catalogue(local_catalogue, local_catalogue)


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="Requires isolated PostgreSQL schema")
def test_export_roundtrip_and_repeat(local_catalogue, tmp_path):
    target = tmp_path / "catalogue.sql"
    export_catalogue(local_catalogue, target)
    script = target.read_text(encoding="utf-8")
    schema = sql.Identifier(f"frame_export_{uuid4().hex}")
    url = os.environ["TEST_POSTGRES_URL"].replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            db.execute(sql.SQL("SET search_path TO {}").format(schema))
            db.execute(script)
            db.execute("UPDATE catalogue_movies SET title = 'old'")
            db.execute("INSERT INTO genres VALUES (99, 'Other')")
            db.execute("INSERT INTO catalogue_movie_genres VALUES (1, 99, 1)")
            db.execute(script)
            rows = db.execute('SELECT title, overview, "cast", runtime FROM catalogue_movies').fetchall()
            assert rows == [(TITLE, OVERVIEW, "Actor", None)]
            assert db.execute("SELECT * FROM catalogue_movie_genres").fetchall() == [(1, 18, 0)]
            assert db.execute("SELECT count(*) FROM genres").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM catalogue_movie_origins").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM catalogue_movie_vod_offers").fetchone() == (2,)
            db.execute("UPDATE catalogue_movie_vod_markets SET checked_at='2099-01-01'")
            db.execute("DELETE FROM catalogue_movie_vod_offers")
            db.execute("UPDATE catalogue_movies SET popularity=0, popularity_checked_at='2099-01-01'")
            db.execute(script)
            assert db.execute("SELECT popularity FROM catalogue_movies").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM catalogue_movie_vod_offers").fetchone() == (0,)
        finally:
            db.rollback()
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
