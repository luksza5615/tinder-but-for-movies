"""Download a complete snapshot before publishing it to the Frame database."""
import argparse
import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import sys
import time

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.db import ROOT, Base, CatalogueMovie, Genre, MovieGenre, SessionLocal, engine, insert_for
from backend.tmdb import Film, ImportFailure, Summary, TMDB


class Snapshot(BaseModel):
    limit: int = Field(gt=0)
    language: str
    periods: list[tuple[date | None, date]] = Field(default_factory=lambda: [(None, date.today())])
    genres: dict[int, str] = Field(default_factory=dict)
    films: dict[int, Film] = Field(default_factory=dict)
    next_page: int = 1
    duplicates: int = 0
    rejected: int = 0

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
    if not snapshot.genres:
        snapshot.genres = await api.genres()
    films = snapshot.films
    while len(films) < snapshot.limit and snapshot.periods:
        page = await api.discover(snapshot.next_page, *snapshot.periods[-1])
        pending = {}
        for record in page.results:
            try:
                movie = Summary.model_validate(record)
            except ValidationError:
                snapshot.rejected += 1
                continue
            if movie.adult or movie.video:
                snapshot.rejected += 1
                continue
            if movie.id in films or movie.id in pending:
                snapshot.duplicates += 1
                continue
            if set(movie.genre_ids).difference(snapshot.genres):
                raise ImportFailure(f"Unknown genre on movie {movie.id}. Refresh the genre list.")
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
        print(f"Page {page.page}: {len(films)}/{snapshot.limit} films, "
              f"{snapshot.duplicates} duplicates, {snapshot.rejected} rejected.", flush=True)
    if len(films) != snapshot.limit:
        raise ImportFailure(f"Only {len(films)} of {snapshot.limit} requested films available. "
                            "Choose a smaller limit or a new import.")


def upsert(db: Session, model, rows: list[dict]):
    statement = insert_for(db, model).values(rows)
    db.execute(statement.on_conflict_do_update(
        index_elements=["id"], set_={key: statement.excluded[key] for key in rows[0] if key != "id"}))


def publish(db: Session, snapshot: Snapshot) -> dict[str, int]:
    """The caller owns one transaction for all chunks, including deactivation."""
    if len(snapshot.films) != snapshot.limit or not snapshot.genres:
        raise ImportFailure("Refusing to publish an incomplete catalogue.")
    imported_at = datetime.now(timezone.utc)
    previous = dict(db.execute(select(CatalogueMovie.id, CatalogueMovie.active)).all())
    upsert(db, Genre, [{"id": key, "name": "Sci-Fi" if name == "Science Fiction" else name}
                       for key, name in snapshot.genres.items()])
    db.execute(update(CatalogueMovie).where(CatalogueMovie.active).values(active=False))
    films = list(snapshot.films.values())
    # Keep multi-row statements below SQLite's traditional bind parameter limit.
    for offset in range(0, len(films), 50):
        batch = films[offset:offset + 50]
        rows = [dict(movie.model_dump(exclude={"genre_ids"}), active=True, imported_at=imported_at)
                for movie in batch]
        upsert(db, CatalogueMovie, rows)
        db.execute(delete(MovieGenre).where(MovieGenre.movie_id.in_([movie.id for movie in batch])))
        links = [{"movie_id": movie.id, "genre_id": genre, "position": position}
                 for movie in batch for position, genre in enumerate(movie.genre_ids)]
        if links:
            db.execute(insert(MovieGenre), links)
    return {
        "inserted": len(snapshot.films.keys() - previous.keys()),
        "refreshed": len(snapshot.films.keys() & previous.keys()),
        "retired": sum(active for key, active in previous.items() if key not in snapshot.films),
    }


async def run(args: argparse.Namespace):
    key = os.getenv("TMDB_API_KEY", "").strip()
    if not key:
        raise ImportFailure("Set TMDB_API_KEY to the TMDB v3 API key.")
    checkpoint = ROOT / ".cache" / "tmdb-import.json"
    if args.resume:
        if not checkpoint.is_file():
            raise ImportFailure("No unfinished import. Run without --resume.")
        snapshot = Snapshot.model_validate_json(checkpoint.read_bytes())
        if (snapshot.limit, snapshot.language) != (args.limit, args.language):
            raise ImportFailure("Use the original --limit and --language when resuming.")
    else:
        snapshot = Snapshot(limit=args.limit, language=args.language)
        if not args.dry_run:
            snapshot.save(checkpoint)
    async with httpx.AsyncClient(timeout=20) as client:
        await download(TMDB(client, key, args.language), snapshot, None if args.dry_run else checkpoint)
    if args.dry_run:
        print(f"Dry run: {len(snapshot.films)} valid films. Database unchanged.")
        return
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as db:
        stats = publish(db, snapshot)
    try:
        checkpoint.unlink(missing_ok=True)
    except OSError:
        # The database transaction has already committed.
        print("Warning: could not remove the completed checkpoint. Start the next import without --resume.",
              file=sys.stderr)
    print(f"Published {len(snapshot.films)} films ({stats['inserted']} inserted, "
          f"{stats['refreshed']} refreshed, {stats['retired']} retired).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", default=1000, type=int, help="Target number of active films (default 1000)")
    parser.add_argument("--language", default="en-US", help="TMDB metadata language (default en-US)")
    parser.add_argument("--dry-run", action="store_true", help="Download and validate without publishing")
    parser.add_argument("--resume", action="store_true", help="Continue the last unfinished import")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # v3 query strings contain the key
    try:
        asyncio.run(run(args))
    except (ImportFailure, OSError, ValidationError) as error:
        sys.exit(f"Import failed: {error}")
    except SQLAlchemyError as error:
        sys.exit(f"Import failed: database error ({type(error).__name__}). Check DATABASE_URL and permissions.")


if __name__ == "__main__":
    main()
