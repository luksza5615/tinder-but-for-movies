"""Export just the active SQLite catalogue to a standalone PostgreSQL script."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

from psycopg import sql
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from backend.db import (ROOT, CatalogueMovie, Genre, MovieGenre, MovieOrigin,
                        MovieVodMarket, MovieVodOffer, Season, Series, SeriesCreator, VodProvider)
from backend.enrichment import Relationships


def read_catalogue(source: Path):
    # Explicit read-only SQLite connection, independent of DATABASE_URL.
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        db.row_factory = sqlite3.Row
        genres = db.execute("SELECT id, name FROM genres ORDER BY id").fetchall()
        movies = db.execute("SELECT * FROM catalogue_movies WHERE active ORDER BY id").fetchall()
        links = db.execute("""
            SELECT g.movie_id, g.genre_id, g.position
            FROM catalogue_movie_genres g JOIN catalogue_movies m ON m.id = g.movie_id
            WHERE m.active ORDER BY g.movie_id, g.position
        """).fetchall()
        relations = Relationships()
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='series'").fetchone():
            relations.series = db.execute(
                "SELECT * FROM series WHERE movie_id IN (SELECT id FROM catalogue_movies WHERE active)"
            ).fetchall()
            relations.seasons = db.execute(
                "SELECT * FROM seasons WHERE series_id IN (SELECT id FROM catalogue_movies WHERE active)"
            ).fetchall()
            relations.creators = db.execute(
                "SELECT * FROM series_creators WHERE series_id IN (SELECT id FROM catalogue_movies WHERE active)"
            ).fetchall()
        elif any(row["id"] < 0 for row in movies):
            raise ValueError("Migrate the source catalogue to revision 003 before exporting TV series.")
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='catalogue_movie_vod_markets'").fetchone():
            def active_rows(model):
                return db.execute(f"SELECT r.* FROM {model.__tablename__} r "
                                  "JOIN catalogue_movies m ON m.id=r.movie_id WHERE m.active").fetchall()

            relations.origins = active_rows(MovieOrigin)
            relations.markets = active_rows(MovieVodMarket)
            relations.offers = active_rows(MovieVodOffer)
            used = {r["provider_id"] for r in relations.offers}
            relations.providers = {r["id"]: r for r in db.execute("SELECT * FROM vod_providers")
                                   if r["id"] in used}
    if not genres or not movies:
        raise ValueError("The source catalogue is empty.")
    if {r["genre_id"] for r in links} - {r["id"] for r in genres}:
        raise ValueError("The catalogue references an unknown genre.")
    return genres, movies, links, relations


def inserts(model, rows, temporary=False):
    table = model.__table__
    # Older SQLite catalogues and import batches omit optional metadata.
    if not rows:
        return
    columns = [c.name for c in table.columns if c.name in rows[0].keys()]
    names = [sql.Identifier(name).as_string() for name in columns]
    target = "incoming_" + table.name if temporary else table.name
    prefix = f"INSERT INTO {target} ({', '.join(names)}) VALUES\n"
    suffix = ";"
    if not temporary and model in (Genre, VodProvider):
        assignments = ", ".join(f"{n} = EXCLUDED.{n}" for n in names if n != '"id"')
        suffix = f"\nON CONFLICT (id) DO UPDATE SET {assignments};"
    for start in range(0, len(rows), 100):
        values = []
        for row in rows[start:start + 100]:
            fields = []
            for name in columns:
                # SQLite uses 0/1 for booleans. Let psycopg quote all values,
                # including apostrophes, backslashes and multiline overviews.
                value = bool(row[name]) if name == "active" else row[name]
                fields.append(sql.Literal(value).as_string())
            values.append("(" + ", ".join(fields) + ")")
        yield prefix + ",\n".join(values) + suffix


def merge_movies():
    # Metadata, popularity and the base catalogue can be refreshed independently.
    updates = []
    for column in CatalogueMovie.__table__.columns:
        if column.name == "id":
            continue
        name = sql.Identifier(column.name).as_string()
        clock = "imported_at"
        value = f"EXCLUDED.{name}"
        if column.name == "original_language":
            updates.append(f"{name} = COALESCE({value}, m.{name})")
            continue
        if column.name in ("popularity", "popularity_checked_at"):
            clock = "popularity_checked_at"
        elif column.name.endswith("_pl") or column.name == "metadata_checked_at":
            clock = "metadata_checked_at"
            value = f"COALESCE({value}, m.{name})"
        updates.append(f"{name} = CASE WHEN m.{clock} IS NULL OR m.{clock} <= EXCLUDED.{clock} "
                       f"THEN {value} ELSE m.{name} END")
    return ("INSERT INTO catalogue_movies AS m SELECT * FROM incoming_catalogue_movies "
            "ON CONFLICT (id) DO UPDATE SET " + ", ".join(updates) + ";")


def export_catalogue(source: Path, output: Path):
    if output.suffix.lower() != ".sql" or output.resolve() == source.resolve():
        raise ValueError("Choose a separate .sql output file.")
    return write_catalogue_sql(output, *read_catalogue(source))


def write_catalogue_sql(output: Path, genres, movies, links, relations: Relationships):
    """Write either SQLite rows or a freshly downloaded batch as PostgreSQL SQL."""
    parts = [
        f"-- Frame: {len(movies)} active movies, {len(genres)} genres, {len(links)} links.",
        "-- Run the entire file in the same PostgreSQL database and schema as Frame.",
        "BEGIN;",
        "SET LOCAL client_encoding = 'UTF8';",
        "SET LOCAL standard_conforming_strings = on;",
        "SET LOCAL TIME ZONE 0;",  # SQLite stores the UTC timestamps without an offset.
        "SET LOCAL lock_timeout = '10s';",
    ]
    dialect = postgresql.dialect()
    for model in (Genre, CatalogueMovie, Series, Season, SeriesCreator, MovieGenre, MovieOrigin,
                  VodProvider, MovieVodMarket, MovieVodOffer):
        table = model.__table__
        parts.append(str(CreateTable(table, if_not_exists=True).compile(dialect=dialect)).strip() + ";")
        for index in table.indexes:
            parts.append(str(CreateIndex(index, if_not_exists=True).compile(dialect=dialect)) + ";")

    parts.extend(inserts(Genre, genres))
    for model, rows in ((CatalogueMovie, movies), (MovieOrigin, relations.origins),
                        (MovieVodMarket, relations.markets), (MovieVodOffer, relations.offers),
                        (Series, relations.series), (Season, relations.seasons),
                        (SeriesCreator, relations.creators), (MovieGenre, links)):
        table = model.__tablename__
        parts.append(f"CREATE TEMP TABLE incoming_{table} (LIKE {table}) ON COMMIT DROP;")
        parts.extend(inserts(model, rows, temporary=True))
    parts.extend(inserts(VodProvider, list(relations.providers.values())))
    parts.append(merge_movies())
    # Only replace TV details when this batch won the metadata timestamp comparison.
    parts.append("""
CREATE TEMP TABLE accepted_series ON COMMIT DROP AS
SELECT s.* FROM incoming_series s JOIN incoming_catalogue_movies i ON i.id=s.movie_id
JOIN catalogue_movies m ON m.id=i.id AND m.metadata_checked_at IS NOT DISTINCT FROM i.metadata_checked_at;
DELETE FROM series WHERE movie_id IN (SELECT movie_id FROM accepted_series);
INSERT INTO series SELECT * FROM accepted_series;
INSERT INTO seasons SELECT * FROM incoming_seasons WHERE series_id IN (SELECT movie_id FROM accepted_series);
INSERT INTO series_creators SELECT * FROM incoming_series_creators WHERE series_id IN (SELECT movie_id FROM accepted_series);
""")
    # Replace only associations for the IDs in this export, preserving other films.
    ids = ", ".join(str(int(movie["id"])) for movie in movies)
    parts.append(f"""DELETE FROM catalogue_movie_genres WHERE movie_id IN ({ids})
    AND movie_id IN (SELECT id FROM incoming_catalogue_movies JOIN catalogue_movies USING(id, imported_at));
INSERT INTO catalogue_movie_genres
SELECT g.* FROM incoming_catalogue_movie_genres g JOIN incoming_catalogue_movies i ON i.id=g.movie_id
JOIN catalogue_movies m ON m.id=i.id AND m.imported_at=i.imported_at;

DELETE FROM catalogue_movie_origins o USING incoming_catalogue_movies i, catalogue_movies m
WHERE o.movie_id=i.id AND m.id=i.id AND m.metadata_checked_at=i.metadata_checked_at;
INSERT INTO catalogue_movie_origins
SELECT o.* FROM incoming_catalogue_movie_origins o JOIN incoming_catalogue_movies i ON i.id=o.movie_id
JOIN catalogue_movies m ON m.id=i.id AND m.metadata_checked_at=i.metadata_checked_at;

INSERT INTO catalogue_movie_vod_markets SELECT * FROM incoming_catalogue_movie_vod_markets
ON CONFLICT (movie_id, market) DO UPDATE SET checked_at=EXCLUDED.checked_at, link=EXCLUDED.link
WHERE catalogue_movie_vod_markets.checked_at <= EXCLUDED.checked_at;
DELETE FROM catalogue_movie_vod_offers o USING incoming_catalogue_movie_vod_markets i,
catalogue_movie_vod_markets m WHERE (o.movie_id,o.market)=(i.movie_id,i.market)
AND (m.movie_id,m.market,m.checked_at)=(i.movie_id,i.market,i.checked_at);
INSERT INTO catalogue_movie_vod_offers
SELECT o.* FROM incoming_catalogue_movie_vod_offers o
JOIN incoming_catalogue_movie_vod_markets i USING(movie_id,market)
JOIN catalogue_movie_vod_markets m USING(movie_id,market,checked_at);""")
    parts.append(f"""DO $check$
BEGIN
    IF (SELECT count(*) FROM catalogue_movies WHERE id IN ({ids})) <> {len(movies)}
       OR EXISTS (SELECT 1 FROM incoming_catalogue_movie_genres g
          JOIN incoming_catalogue_movies i ON i.id=g.movie_id
          JOIN catalogue_movies m ON m.id=i.id AND m.imported_at=i.imported_at
          WHERE NOT EXISTS (SELECT 1 FROM catalogue_movie_genres x
            WHERE x.movie_id=g.movie_id AND x.genre_id=g.genre_id AND x.position=g.position))
    THEN
        RAISE EXCEPTION 'Incomplete Frame catalogue import';
    END IF;
END;
$check$;""")
    parts.extend(["COMMIT;", "SELECT count(*) AS active_movies FROM catalogue_movies WHERE active;"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    return len(movies), len(genres), len(links)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "frame.db")
    parser.add_argument("--output", type=Path, default=ROOT / "exports" / "frame-catalogue.sql")
    args = parser.parse_args()
    try:
        movies, genres, links = export_catalogue(args.source, args.output)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Export failed: {error}\n")
    print(f"Exported {movies} movies, {genres} genres and {links} links to {args.output}")


if __name__ == "__main__":
    main()
