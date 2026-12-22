"""Merge TMDB movies or TV series into Frame or generate a standalone PostgreSQL script."""
import argparse
import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import sys
import time
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.db import ROOT, CatalogueMovie, Genre, MovieGenre, SessionLocal, engine, insert_for
from backend.enrichment import Relationships
from backend.schema import require_current_schema
from backend.tmdb import Film, ImportFailure, Summary, TMDB, TVSummary
from scripts.export_catalogue import write_catalogue_sql


SORTS = [f"{key}.{direction}" for key in ("popularity", "vote_average", "vote_count",
         "primary_release_date", "first_air_date", "revenue", "title", "original_title") for direction in ("asc", "desc")]


def resolve_ids(value: str, names: dict[int, str], label: str) -> str:
    """Translate English names while preserving TMDB's AND/OR separator."""
    separator = "|" if "|" in value else ","
    if "|" in value and "," in value:
        raise ImportFailure(f"Use either ',' or '|' in {label}, not both.")
    ids = []
    for token in value.split(separator):
        key = token.strip().casefold()
        if label == "genres" and key in ("sci-fi", "scifi"):
            key = "science fiction"
        matches = [str(i) for i, name in names.items() if key in (str(i), name.casefold())]
        if len(matches) != 1:
            raise ImportFailure(f"Unknown or ambiguous {label} entry: {token!r}. Use an English name or TMDB ID.")
        ids.append(matches[0])
    return separator.join(ids)


class Filters(BaseModel):
    year_from: int | None = None
    year_to: int | None = None
    genres: str | None = None
    exclude_genres: str | None = None
    min_rating: float | None = Field(default=None, ge=0, le=10)
    min_votes: int | None = Field(default=None, ge=0)
    max_runtime: int | None = Field(default=None, gt=0)
    original_language: str | None = Field(default=None, pattern=r"^[a-z]{2}(\|[a-z]{2})*$")
    country: str | None = Field(default=None, pattern="^[A-Z]{2}$")
    sort_by: str = "popularity.desc"
    providers: str | None = None
    region: str | None = Field(default=None, pattern="^[A-Z]{2}$")

    def period(self, today: date):
        start = date(self.year_from, 1, 1) if self.year_from is not None else None
        end = min(today, date(self.year_to, 12, 31)) if self.year_to is not None else today
        if start and start > end:
            raise ValueError("The release range is reversed or entirely in the future.")
        return start, end

    @property
    def original_languages(self) -> set[str]:
        return set(self.original_language.split("|")) if self.original_language else set()

    async def query(self, api: TMDB, genres: dict[int, str]):
        params = {
            "sort_by": self.sort_by, "vote_average.gte": self.min_rating,
            "vote_count.gte": self.min_votes, "with_runtime.lte": self.max_runtime,
            "with_origin_country": self.country,
            "region": self.region,
        }
        languages = self.original_languages
        if len(languages) == 1:
            params["with_original_language"] = next(iter(languages))
        if self.genres is not None:
            params["with_genres"] = resolve_ids(self.genres, genres, "genres")
        if self.exclude_genres is not None:
            params["without_genres"] = resolve_ids(self.exclude_genres, genres, "genres")
        if self.providers is not None:
            params["watch_region"] = self.region
            params["with_watch_providers"] = resolve_ids(self.providers, await api.providers(self.region), "providers")
        return {key: value for key, value in params.items() if value is not None}


class Snapshot(BaseModel):
    media_type: Literal["movie", "tv"] = "movie"
    version: int = 2
    limit: int = Field(gt=0)
    language: str
    sql_only: bool = False
    filters: Filters = Field(default_factory=Filters)
    periods: list[tuple[date | None, date]] = Field(default_factory=lambda: [(None, date.today())])
    genres: dict[int, str] = Field(default_factory=dict)
    films: dict[int, Film] = Field(default_factory=dict)
    next_page: int = 1
    duplicates: int = 0
    rejected: int = 0

    def complete(self) -> bool:
        # A narrow search can run out of matches before reaching the requested cap.
        filtered = self.filters.model_dump(exclude={"sort_by"}, exclude_none=True)
        return len(self.films) == self.limit or (
            bool(filtered) and not self.periods and 0 < len(self.films) < self.limit
        )

    def advance(self, total_pages: int):
        if self.next_page < min(total_pages, 500):
            self.next_page += 1
            return
        start, end = self.periods.pop()
        self.next_page = 1
        # Discover caps page numbers at 500. For larger loads, subdivide the
        # exhausted range and deduplicate across all periods, newest first.
        if total_pages > 500 and len(self.films) < self.limit:
            lower = start or date(1800, 1, 1)
            if lower >= end:
                raise ImportFailure(f"Cannot subdivide the TMDB release date {end}.")
            middle = lower + (end - lower) // 2
            self.periods.extend([(start, middle), (middle + timedelta(days=1), end)])

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(self.model_dump_json(), encoding="utf-8")
        # On Windows the sync client can briefly hold either file open after a write.
        for attempt in range(7):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 6:
                    raise
                time.sleep(0.05 * 2 ** attempt)


async def download(api: TMDB, snapshot: Snapshot, checkpoint: Path | None):
    tv = snapshot.media_type == "tv"
    schema = TVSummary if tv else Summary
    if not snapshot.genres:
        snapshot.genres = await api.genres()
    films = snapshot.films
    query = await snapshot.filters.query(api, snapshot.genres)
    # Discover documents only a single original language. Filter OR lists
    # before enrichment to keep one sorted result stream and one checkpoint.
    languages = snapshot.filters.original_languages
    if checkpoint:
        snapshot.save(checkpoint)
    while len(films) < snapshot.limit and snapshot.periods:
        page = await api.discover(snapshot.next_page, *snapshot.periods[-1], **query)
        pending = {}
        for record in page.results:
            if len(languages) > 1 and record.get("original_language") not in languages:
                continue
            try:
                movie = schema.model_validate(record)
            except ValidationError:
                snapshot.rejected += 1
                continue
            if movie.video:
                snapshot.rejected += 1
                continue
            if movie.id in films or movie.id in pending:
                snapshot.duplicates += 1
                continue
            unknown = set(movie.genre_ids).difference(snapshot.genres)
            if unknown:
                snapshot.rejected += 1
                logging.warning("Skipping TMDB %s %s: unknown genre IDs %s",
                                snapshot.media_type, movie.id, sorted(unknown))
                continue
            pending[movie.id] = movie

        # A 404 may leave space for another film on this same page.
        remaining = list(pending.values())
        failure = None
        while remaining and len(films) < snapshot.limit and not failure:
            count = snapshot.limit - len(films)
            batch, remaining = remaining[:count], remaining[count:]
            results = await asyncio.gather(*(api.enrich(m) for m in batch), return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    failure = result
                elif result is None:
                    snapshot.rejected += 1
                else:
                    films[result.id] = result
        # A failed page is replayed, skipping any details already downloaded.
        if not failure:
            snapshot.advance(page.total_pages if page.results else 0)
        if checkpoint:
            snapshot.save(checkpoint)
        if failure:
            raise failure
        print(f"Page {page.page}: {len(films)}/{snapshot.limit} titles, "
              f"{snapshot.duplicates} duplicates, {snapshot.rejected} rejected.", flush=True)
    if not snapshot.complete():
        raise ImportFailure(f"Only {len(films)} of {snapshot.limit} requested titles available. "
                            "Choose a smaller limit or a new import.")


def upsert(db: Session, model, rows: list[dict]):
    statement = insert_for(db, model).values(rows)
    fields = {key: statement.excluded[key] for key in rows[0] if key != "id"}
    if model is CatalogueMovie:
        for name in ("original_language", "title_pl", "overview_pl", "tagline_pl"):
            fields[name] = func.coalesce(fields[name], getattr(model, name))
    db.execute(statement.on_conflict_do_update(index_elements=["id"], set_=fields))


def catalogue_rows(snapshot: Snapshot):
    if not snapshot.complete() or not snapshot.genres:
        raise ImportFailure("Refusing to publish an incomplete catalogue.")
    imported_at = datetime.now(timezone.utc)
    genres = [{"id": key, "name": "Sci-Fi" if name == "Science Fiction" else name}
              for key, name in snapshot.genres.items()]
    relations = Relationships()
    films = []
    links = []
    for movie in snapshot.films.values():
        if (movie.metadata.series is not None) != (snapshot.media_type == "tv"):
            raise ImportFailure("Catalogue media type mismatch.")
        fields = movie.model_dump(exclude={"genre_ids", "metadata"})
        if snapshot.media_type == "tv":
            fields["id"] = -movie.id
        fields.update(relations.collect(fields["id"], movie.metadata))
        films.append(dict(fields, active=True, imported_at=imported_at))
        links.extend({"movie_id": fields["id"], "genre_id": genre, "position": position}
                     for position, genre in enumerate(movie.genre_ids))
    return genres, films, links, relations


def publish(db: Session, snapshot: Snapshot) -> dict[str, int]:
    """Merge a download in one transaction, leaving all other films untouched."""
    genres, films, links, relations = catalogue_rows(snapshot)
    upsert(db, Genre, genres)
    refreshed = 0
    # Keep multi-row statements below SQLite's traditional bind parameter limit.
    for offset in range(0, len(films), 40):
        batch = films[offset:offset + 40]
        ids = [row["id"] for row in batch]
        refreshed += len(db.scalars(select(CatalogueMovie.id).where(CatalogueMovie.id.in_(ids))).all())
        upsert(db, CatalogueMovie, batch)
        db.execute(delete(MovieGenre).where(MovieGenre.movie_id.in_(ids)))
    if links:
        db.execute(insert(MovieGenre), links)
    relations.save(db, [row["id"] for row in films])
    return {"inserted": len(films) - refreshed, "refreshed": refreshed}


async def run(args: argparse.Namespace, filters: Filters):
    key = os.getenv("TMDB_API_KEY", "").strip()
    if not key:
        raise ImportFailure("Set TMDB_API_KEY to the TMDB v3 API key.")
    media_type = getattr(args, "media_type", "movie")
    filename = "tmdb-tv-import.json" if media_type == "tv" else "tmdb-import.json"
    checkpoint = ROOT / ".cache" / filename
    if args.resume:
        if not checkpoint.is_file():
            raise ImportFailure("No unfinished import. Run without --resume.")
        try:
            snapshot = Snapshot.model_validate_json(checkpoint.read_bytes())
        except ValidationError:
            raise ImportFailure("Invalid or outdated checkpoint. Restart without --resume.") from None
        if "version" not in snapshot.model_fields_set or snapshot.version != 2:
            raise ImportFailure("Outdated checkpoint. Restart without --resume.")
        if "filters" not in snapshot.model_fields_set:
            raise ImportFailure("This checkpoint predates adult-inclusive discovery. Restart without --resume.")
        if snapshot.sql_only and not (args.sql_only or args.dry_run):
            raise ImportFailure("Resume this SQL-only download with --sql FILE --sql-only.")
        if (snapshot.media_type, snapshot.limit, snapshot.language, snapshot.filters) != (media_type, args.limit, args.language, filters):
            raise ImportFailure("Use the original --limit, --language and filters when resuming.")
    else:
        snapshot = Snapshot(media_type=media_type, limit=args.limit, language=args.language, filters=filters, sql_only=args.sql_only,
                            periods=[filters.period(date.today())])
    if not (args.dry_run or args.sql_only):
        require_current_schema(engine)
    async with httpx.AsyncClient(timeout=20) as client:
        await download(TMDB(client, key, args.language, media_type), snapshot, None if args.dry_run else checkpoint)
    if args.dry_run:
        print(f"Dry run: {len(snapshot.films)} valid titles. Database unchanged.")
        return
    if args.sql:
        write_catalogue_sql(args.sql, *catalogue_rows(snapshot))
        print(f"Wrote {len(snapshot.films)} titles to {args.sql}")
    if not args.sql_only:
        with SessionLocal.begin() as db:
            stats = publish(db, snapshot)
        print(f"Published {len(snapshot.films)} titles ({stats['inserted']} inserted, "
              f"{stats['refreshed']} refreshed).")
    try:
        checkpoint.unlink(missing_ok=True)
    except OSError:
        print("Warning: could not remove the completed checkpoint. Start the next import without --resume.",
              file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media-type", choices=("movie", "tv"), default="movie")
    parser.add_argument("--limit", default=1000, type=int, help="Titles to fetch (cap for filtered imports, default 1000)")
    parser.add_argument("--language", default="en-US", help="TMDB metadata language (default en-US)")
    parser.add_argument("--dry-run", action="store_true", help="Download and validate without publishing")
    parser.add_argument("--resume", action="store_true", help="Continue the last unfinished import")
    parser.add_argument("--sql", type=Path, metavar="FILE", help="Also write this batch as PostgreSQL SQL")
    parser.add_argument("--sql-only", action="store_true", help="With --sql, skip database writes")
    group = parser.add_argument_group("TMDB filters", "Names or IDs: ',' means AND, '|' means OR. Quote lists.")
    group.add_argument("--year", type=int, help="Primary release year")
    group.add_argument("--year-from", type=int, help="First release year (inclusive)")
    group.add_argument("--year-to", type=int, help="Last release year (inclusive)")
    group.add_argument("--genres", help="English genre names or TMDB IDs")
    group.add_argument("--exclude-genres", help="Comma-separated English genre names or TMDB IDs")
    group.add_argument("--min-rating", type=float, help="Minimum TMDB rating (0-10)")
    group.add_argument("--min-votes", type=int, help="Minimum number of votes")
    group.add_argument("--max-runtime", type=int, help="Maximum runtime in minutes")
    group.add_argument("--original-language", type=str.lower,
                       help='Original language code or quoted OR list, e.g. en or "en|pl"')
    group.add_argument("--country", type=str.upper, help="Production country code, e.g. US")
    group.add_argument("--sort-by", choices=SORTS, default="popularity.desc", help="Default: popularity.desc")
    group.add_argument("--providers", help="Provider names or TMDB IDs, requires --region")
    group.add_argument("--region", type=str.upper, help="Release and streaming market, e.g. PL")
    args = parser.parse_args()
    sort = args.sort_by.split(".")[0]
    if (args.media_type == "movie" and sort == "first_air_date") or (
        args.media_type == "tv" and sort in {"primary_release_date", "revenue", "title", "original_title"}
    ):
        parser.error("Unsupported sort for this media type")
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.sql_only and not args.sql:
        parser.error("--sql-only requires --sql FILE")
    if args.sql and (args.sql.suffix.lower() != ".sql" or args.dry_run):
        parser.error("--sql requires a .sql file and cannot be combined with --dry-run")
    if args.year is not None:
        if args.year_from is not None or args.year_to is not None:
            parser.error("Use --year or a year range, not both")
        args.year_from = args.year_to = args.year
    if args.providers is not None and not args.region:
        parser.error("--providers requires --region")
    if args.exclude_genres and "|" in args.exclude_genres:
        parser.error("Use commas for --exclude-genres")
    try:
        filters = Filters.model_validate(vars(args))
        filters.period(date.today())
    except ValueError as error:
        parser.error(str(error))
    logging.getLogger("httpx").setLevel(logging.WARNING)  # v3 query strings contain the key
    try:
        asyncio.run(run(args, filters))
    except (ImportFailure, OSError, ValueError, RuntimeError) as error:
        sys.exit(f"Import failed: {error}")
    except SQLAlchemyError as error:
        sys.exit(f"Import failed: database error ({type(error).__name__}). Check DATABASE_URL and permissions.")


if __name__ == "__main__":
    main()
