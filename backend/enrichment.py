"""Translate a verified TMDB response into catalogue and relationship rows."""
from dataclasses import dataclass, field

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from backend.db import (CatalogueMovie, MovieOrigin, MovieVodMarket, MovieVodOffer,
                        Season, Series, SeriesCreator, VodProvider, insert_for)
from backend.tmdb import ACCESS_TYPES, Metadata


@dataclass
class Relationships:
    series: list[dict] = field(default_factory=list)
    seasons: list[dict] = field(default_factory=list)
    creators: list[dict] = field(default_factory=list)
    origins: list[dict] = field(default_factory=list)
    providers: dict[int, dict] = field(default_factory=dict)
    markets: list[dict] = field(default_factory=list)
    offers: list[dict] = field(default_factory=list)

    def collect(self, movie_id: int, data: Metadata, *, include_market=True) -> dict:
        fields = dict(original_language=data.original_language, popularity=data.popularity, popularity_checked_at=data.checked_at)
        if data.series is not None:
            show = data.series
            self.series.append(dict(movie_id=movie_id, **show.model_dump(exclude={"seasons", "creators"})))
            self.seasons.extend(dict(series_id=movie_id, **s.model_dump()) for s in show.seasons)
            self.creators.extend(dict(series_id=movie_id, position=i, name=name)
                                 for i, name in enumerate(show.creators))
        if data.polish is not None:
            fields.update(metadata_checked_at=data.checked_at,
                          title_pl=data.polish.title or None, overview_pl=data.polish.overview or None,
                          tagline_pl=data.polish.tagline or None)
            self.origins.extend(dict(movie_id=movie_id, country_code=c) for c in data.origins)
        if not include_market:
            return fields
        pair = dict(movie_id=movie_id, market="PL")
        self.markets.append(dict(**pair, checked_at=data.checked_at, link=data.market.link))
        for kind in ACCESS_TYPES:
            seen = set()
            for item in getattr(data.market, kind):
                key = item.provider_id
                if key in seen:
                    continue
                seen.add(key)
                self.providers[key] = dict(id=key, name=item.provider_name, logo_path=item.logo_path)
                self.offers.append(dict(**pair, provider_id=key, access_type=kind))
        return fields

    def save(self, db: Session, origin_ids: list[int]):
        if self.series:
            stmt = insert_for(db, Series)
            db.execute(stmt.on_conflict_do_update(index_elements=["movie_id"], set_={
                key: stmt.excluded[key] for key in self.series[0] if key != "movie_id"
            }), self.series)
            for model, rows in ((Season, self.seasons), (SeriesCreator, self.creators)):
                for offset in range(0, len(self.series), 500):
                    ids = [row["movie_id"] for row in self.series[offset:offset + 500]]
                    db.execute(delete(model).where(model.series_id.in_(ids)))
                if rows:
                    db.execute(insert(model), rows)
        if origin_ids:
            for offset in range(0, len(origin_ids), 500):
                db.execute(delete(MovieOrigin).where(MovieOrigin.movie_id.in_(origin_ids[offset:offset + 500])))
            if self.origins:
                db.execute(insert(MovieOrigin), self.origins)
        if self.providers:
            stmt = insert_for(db, VodProvider)
            db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={
                "name": stmt.excluded.name, "logo_path": stmt.excluded.logo_path,
            }), list(self.providers.values()))
        if self.markets:
            stmt = insert_for(db, MovieVodMarket.__table__)
            db.execute(stmt.on_conflict_do_update(index_elements=["movie_id", "market"], set_={
                "checked_at": stmt.excluded.checked_at, "link": stmt.excluded.link,
            }), self.markets)
            for offset in range(0, len(self.markets), 500):
                ids = [row["movie_id"] for row in self.markets[offset:offset + 500]]
                db.execute(delete(MovieVodOffer).where(
                    MovieVodOffer.market == "PL", MovieVodOffer.movie_id.in_(ids)))
            if self.offers:
                db.execute(insert(MovieVodOffer), self.offers)


def refresh_rows(db: Session, results: dict[int, Metadata], missing_only=False) -> int:
    """Preserve base fields, vote history and the last known non-empty translations."""
    relations = Relationships()
    origin_ids = []
    retained = 0
    checked_markets = set()
    if missing_only:
        checked_markets = set(db.scalars(select(MovieVodMarket.movie_id).where(
            MovieVodMarket.market == "PL", MovieVodMarket.movie_id.in_(results))))
    movies = db.scalars(select(CatalogueMovie).where(CatalogueMovie.id.in_(results)).with_for_update())
    for movie in movies:
        data = results[movie.id]
        if missing_only and movie.metadata_checked_at is not None:
            data = data.model_copy(update={"polish": None, "origins": None, "series": None})
        fields = relations.collect(movie.id, data, include_market=movie.id not in checked_markets)
        if missing_only and movie.popularity_checked_at is not None:
            del fields["popularity"], fields["popularity_checked_at"]
        if missing_only and movie.original_language:
            del fields["original_language"]
        if data.polish is not None:
            origin_ids.append(movie.id)
        for key, value in fields.items():
            if value is None and getattr(movie, key):
                retained += 1
            else:
                setattr(movie, key, value)
    relations.save(db, origin_ids)
    return retained
