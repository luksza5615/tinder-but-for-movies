"""Database reads shared by recommendations, watchlists and voting."""
from collections.abc import Collection
from datetime import date, timezone
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import case, extract, func, select
from sqlalchemy.orm import Session

from backend.db import (CatalogueMovie, DiscoveredMovie, Genre, MovieGenre, MovieOrigin,
                        MovieVodMarket, MovieVodOffer, Profile, Season, Series, SeriesCreator, VodProvider, Vote)


class Preferences(BaseModel):
    media_types: list[Literal["movie", "tv"]] = Field(default_factory=list, max_length=2)
    languages: list[Literal["PL", "EN", "Others"]] = Field(default_factory=list, max_length=3)
    vod: list[Literal["Netflix", "HBO Max", "Amazon Video", "Amazon Prime Video", "Player",
                      "CANAL+", "Premiery Canal+", "TVP"]] = Field(default_factory=list, max_length=8)
    genres: list[str] = Field(default_factory=list, max_length=50)
    min_year: int | None = Field(default=1990, ge=1000, le=9999)
    min_rating: float = Field(default=0, ge=0, le=10)
    max_runtime: int = Field(default=240, ge=60, le=240)


def catalogue_size(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(CatalogueMovie).where(CatalogueMovie.active))


def genre_names(db: Session) -> list[str]:
    return list(db.scalars(select(Genre.name).order_by(Genre.name)))


def movie_cards(db: Session, ids: Collection[int]) -> dict[int, dict]:
    """Include retired films for existing votes. Prefer catalogue metadata over search cards."""
    if not ids:
        return {}
    cards = {}
    for movie in db.scalars(select(CatalogueMovie).where(CatalogueMovie.id.in_(ids))):
        cards[movie.id] = {
            "id": movie.id, "title": movie.title,
            "title_pl": movie.title_pl, "overview_pl": movie.overview_pl, "tagline_pl": movie.tagline_pl,
            "popularity": movie.popularity, "vote_count": movie.vote_count,
            "origin_countries": [], "vod": {},
            "year": movie.release_date.year if movie.release_date else None,
            "rating": movie.rating, "runtime": movie.runtime, "genres": [],
            "director": movie.director, "cast": movie.cast, "overview": movie.overview,
            "tagline": movie.tagline, "poster": movie.poster_path,
            "backdrop": movie.backdrop_path, "color": "#38464a",
        }
    tv_ids = [key for key in cards if key < 0]
    if tv_ids:
        for show in db.scalars(select(Series).where(Series.movie_id.in_(tv_ids))):
            cards[show.movie_id].update(media_type="tv", tmdb_id=-show.movie_id, series={
                "number_of_seasons": show.number_of_seasons, "number_of_episodes": show.number_of_episodes,
                "last_air_date": show.last_air_date.isoformat() if show.last_air_date else None,
                "status": show.status, "type": show.type, "seasons": [], "creators": [],
            })
        creators = select(SeriesCreator).where(SeriesCreator.series_id.in_(tv_ids)).order_by(SeriesCreator.position)
        for creator in db.scalars(creators):
            cards[creator.series_id]["series"]["creators"].append(creator.name)
        seasons = select(Season).where(Season.series_id.in_(tv_ids)).order_by(Season.season_number)
        for season in db.scalars(seasons):
            cards[season.series_id]["series"]["seasons"].append({
                "id": season.id, "season_number": season.season_number, "name": season.name,
                "episode_count": season.episode_count, "poster_path": season.poster_path,
                "air_date": season.air_date.isoformat() if season.air_date else None,
            })
    if cards:
        origins = select(MovieOrigin).where(MovieOrigin.movie_id.in_(cards)).order_by(MovieOrigin.country_code)
        for origin in db.scalars(origins):
            cards[origin.movie_id]["origin_countries"].append(origin.country_code)
        markets = select(MovieVodMarket).where(MovieVodMarket.movie_id.in_(cards))
        for market in db.scalars(markets):
            checked = market.checked_at
            if checked.tzinfo is None:
                checked = checked.replace(tzinfo=timezone.utc)
            cards[market.movie_id]["vod"][market.market] = {
                "checked_at": checked.isoformat(), "link": market.link,
                "source": "JustWatch", "providers": [],
            }
        offers = (select(MovieVodOffer, VodProvider).join(VodProvider)
                  .where(MovieVodOffer.movie_id.in_(cards))
                  .order_by(VodProvider.name, VodProvider.id, MovieVodOffer.access_type))
        for offer, provider in db.execute(offers):
            market = cards[offer.movie_id]["vod"].get(offer.market)
            if market is None:
                continue
            providers = market["providers"]
            if not providers or providers[-1]["id"] != provider.id:
                providers.append({"id": provider.id, "name": provider.name,
                                  "logo_path": provider.logo_path, "access_types": []})
            providers[-1]["access_types"].append(offer.access_type)
        genres = (select(MovieGenre.movie_id, Genre.name).join(Genre)
                  .where(MovieGenre.movie_id.in_(cards.keys())).order_by(MovieGenre.position))
        for movie_id, name in db.execute(genres):
            cards[movie_id]["genres"].append(name)
    missing = set(ids) - cards.keys()
    if missing:
        cards.update(db.execute(select(DiscoveredMovie.id, DiscoveredMovie.card)
                                .where(DiscoveredMovie.id.in_(missing))).all())
    return cards


def genre_affinity(db: Session, profile_id: int) -> dict[str, float]:
    weights = {"like": 1.0, "pass": -0.3, "watched": 0.0}
    totals = (select(Genre.name, func.sum(case(weights, value=Vote.action)))
              .select_from(Vote).join(MovieGenre, MovieGenre.movie_id == Vote.movie_id).join(Genre)
              .where(Vote.profile_id == profile_id).group_by(Genre.name))
    affinity = dict(db.execute(totals).all())
    # Screenward-only films have genres in the cached card, not in the catalogue.
    searches = (select(Vote.action, DiscoveredMovie.card)
                .join(DiscoveredMovie, DiscoveredMovie.id == Vote.movie_id)
                .where(Vote.profile_id == profile_id,
                       ~select(CatalogueMovie.id).where(CatalogueMovie.id == Vote.movie_id).exists()))
    for action, card in db.execute(searches):
        for genre in card["genres"]:
            name = "Sci-Fi" if genre == "Science Fiction" else genre
            affinity[name] = affinity.get(name, 0) + weights[action]
    return affinity


def recommend(db: Session, profile: Profile, limit: int, prefer_id: int | None, prefs: Preferences) -> list[dict]:
    affinity = genre_affinity(db, profile.id)
    seen = select(Vote.id).where(Vote.profile_id == profile.id, Vote.movie_id == CatalogueMovie.id)
    query = select(CatalogueMovie.id).where(
        CatalogueMovie.active, ~seen.exists(),
        CatalogueMovie.rating >= prefs.min_rating,
        (CatalogueMovie.runtime <= prefs.max_runtime) |
        ((CatalogueMovie.id < 0) & CatalogueMovie.runtime.is_(None) & (prefs.max_runtime == 240)),
    )
    if prefs.min_year is not None:
        query = query.where(CatalogueMovie.release_date >= date(prefs.min_year, 1, 1))
    types = set(prefs.media_types)
    if len(types) == 1:
        query = query.where(CatalogueMovie.id < 0 if "tv" in types else CatalogueMovie.id > 0)
    languages = set(prefs.languages)
    if languages and len(languages) < 3:
        language = CatalogueMovie.original_language
        if "Others" in languages:
            excluded = {"PL", "EN"} - languages
            query = query.where(language.not_in([code.lower() for code in excluded]))
        else:
            query = query.where(language.in_([code.lower() for code in languages]))
    if prefs.vod:
        offers = (select(MovieVodOffer.movie_id).join(VodProvider)
                  .where(MovieVodOffer.movie_id == CatalogueMovie.id, MovieVodOffer.market == "PL",
                         VodProvider.name.in_(prefs.vod)))
        query = query.where(offers.exists())
    if prefs.genres:
        matches = (select(MovieGenre.movie_id).join(Genre)
                   .where(MovieGenre.movie_id == CatalogueMovie.id, Genre.name.in_(prefs.genres)))
        query = query.where(matches.exists())
    if prefer_id is not None:
        # Undo may bring back a film that would otherwise fall outside the limited deck.
        query = query.order_by((CatalogueMovie.id == prefer_id).desc())
    query = query.order_by(CatalogueMovie.popularity.desc(),
                           extract("year", CatalogueMovie.release_date).desc().nulls_last(),
                           CatalogueMovie.rating.desc(), CatalogueMovie.id)
    ids = db.scalars(query.limit(limit)).all()
    cards = movie_cards(db, ids)
    result = []
    for movie_id in ids:
        movie = cards[movie_id]
        favourite = next((g for g in movie["genres"] if affinity.get(g, 0) > 0), None)
        selected = next((g for g in movie["genres"] if g in prefs.genres), None)
        reason = (f"More {favourite.lower()} to fall for" if favourite else
                  f"For your love of {selected.lower()}" if selected else
                  "A series picked for you" if movie_id < 0 else "A little movie magic, picked for you")
        result.append({**movie, "reason": reason})
    return result
