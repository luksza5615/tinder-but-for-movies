"""Shared database configuration and models for the API and catalogue importer."""
from datetime import date, datetime
import os
from pathlib import Path

from sqlalchemy import (JSON, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint,
                        create_engine)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parent.parent


def database_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    return create_engine(url, pool_pre_ping=True)


engine = database_engine(os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'frame.db'}"))
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class DiscoveredMovie(Base):
    __tablename__ = "discovered_movies"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    card: Mapped[dict] = mapped_column(JSON)


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    preferences: Mapped[dict] = mapped_column(JSON, default=lambda: {"genres": [], "min_rating": 0, "max_runtime": 240})


class Vote(Base):
    __tablename__ = "votes"
    __table_args__ = (UniqueConstraint("profile_id", "movie_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("profiles.id"), index=True)
    movie_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(12))


class Event(Base):
    __tablename__ = "vote_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("profiles.id"), index=True)
    movie_id: Mapped[int] = mapped_column(Integer)
    previous_action: Mapped[str | None] = mapped_column(String(12), nullable=True)


class CatalogueMovie(Base):
    __tablename__ = "catalogue_movies"
    __table_args__ = (Index("ix_catalogue_active_popularity", "active", "popularity", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    # Positive TMDB movie IDs and negated TMDB TV IDs share the voting namespace.
    title: Mapped[str]
    original_language: Mapped[str | None] = mapped_column(String(2))
    release_date: Mapped[date | None]
    rating: Mapped[float]
    vote_count: Mapped[int]
    popularity: Mapped[float]
    runtime: Mapped[int | None]
    overview: Mapped[str]
    tagline: Mapped[str]
    director: Mapped[str]
    cast: Mapped[str]
    poster_path: Mapped[str]
    backdrop_path: Mapped[str]
    active: Mapped[bool]
    title_pl: Mapped[str | None]
    overview_pl: Mapped[str | None]
    tagline_pl: Mapped[str | None]
    metadata_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    popularity_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Series(Base):
    __tablename__ = "series"
    movie_id: Mapped[int] = mapped_column(ForeignKey("catalogue_movies.id", ondelete="CASCADE"), primary_key=True)
    number_of_seasons: Mapped[int]
    number_of_episodes: Mapped[int]
    last_air_date: Mapped[date | None]
    status: Mapped[str]
    type: Mapped[str]


class Season(Base):
    __tablename__ = "seasons"
    series_id: Mapped[int] = mapped_column(ForeignKey("series.movie_id", ondelete="CASCADE"), primary_key=True)
    season_number: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[int]  # TMDB season ID
    name: Mapped[str]
    episode_count: Mapped[int]
    air_date: Mapped[date | None]
    poster_path: Mapped[str | None]


class SeriesCreator(Base):
    __tablename__ = "series_creators"
    series_id: Mapped[int] = mapped_column(ForeignKey("series.movie_id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


class MovieOrigin(Base):
    __tablename__ = "catalogue_movie_origins"
    movie_id: Mapped[int] = mapped_column(ForeignKey("catalogue_movies.id"), primary_key=True)
    country_code: Mapped[str] = mapped_column(String(2), primary_key=True)


class VodProvider(Base):
    __tablename__ = "vod_providers"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]
    logo_path: Mapped[str | None]


class MovieVodMarket(Base):
    __tablename__ = "catalogue_movie_vod_markets"
    movie_id: Mapped[int] = mapped_column(ForeignKey("catalogue_movies.id"), primary_key=True)
    market: Mapped[str] = mapped_column(String(2), primary_key=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    link: Mapped[str | None]


class MovieVodOffer(Base):
    __tablename__ = "catalogue_movie_vod_offers"
    __table_args__ = (
        ForeignKeyConstraint(["movie_id", "market"],
                             ["catalogue_movie_vod_markets.movie_id", "catalogue_movie_vod_markets.market"]),
    )
    movie_id: Mapped[int] = mapped_column(primary_key=True)
    market: Mapped[str] = mapped_column(String(2), primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("vod_providers.id"), primary_key=True)
    access_type: Mapped[str] = mapped_column(String(16), primary_key=True)


class Genre(Base):
    __tablename__ = "genres"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(unique=True)


class MovieGenre(Base):
    __tablename__ = "catalogue_movie_genres"
    __table_args__ = (Index("ix_genre_movie", "genre_id", "movie_id"),)
    movie_id: Mapped[int] = mapped_column(ForeignKey("catalogue_movies.id"), primary_key=True)
    genre_id: Mapped[int] = mapped_column(ForeignKey("genres.id"), primary_key=True)
    position: Mapped[int]


def insert_for(db: Session, model):
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    return insert(model)
