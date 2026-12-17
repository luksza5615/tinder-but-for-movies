"""Export just the active SQLite catalogue to a standalone PostgreSQL script."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

from psycopg import sql
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from backend.db import ROOT, CatalogueMovie, Genre, MovieGenre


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
    if not genres or not movies:
        raise ValueError("The source catalogue is empty.")
    if {r["genre_id"] for r in links} - {r["id"] for r in genres}:
        raise ValueError("The catalogue references an unknown genre.")
    return genres, movies, links


def inserts(model, rows):
    table = model.__table__
    columns = [c.name for c in table.columns]
    names = [sql.Identifier(name).as_string() for name in columns]
    prefix = f"INSERT INTO {table.name} ({', '.join(names)}) VALUES\n"
    suffix = ";"
    if model is not MovieGenre:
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


def export_catalogue(source: Path, output: Path):
    if output.suffix.lower() != ".sql" or output.resolve() == source.resolve():
        raise ValueError("Choose a separate .sql output file.")
    return write_catalogue_sql(output, *read_catalogue(source))


def write_catalogue_sql(output: Path, genres, movies, links):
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
    for model in (Genre, CatalogueMovie, MovieGenre):
        table = model.__table__
        parts.append(str(CreateTable(table, if_not_exists=True).compile(dialect=dialect)).strip() + ";")
        for index in table.indexes:
            parts.append(str(CreateIndex(index, if_not_exists=True).compile(dialect=dialect)) + ";")

    parts.extend(inserts(Genre, genres))
    parts.extend(inserts(CatalogueMovie, movies))
    # Replace only associations for the IDs in this export, preserving other films.
    ids = ", ".join(str(int(movie["id"])) for movie in movies)
    parts.append(f"DELETE FROM catalogue_movie_genres WHERE movie_id IN ({ids});")
    parts.extend(inserts(MovieGenre, links))
    parts.append(f"""DO $check$
BEGIN
    IF (SELECT count(*) FROM catalogue_movies WHERE active AND id IN ({ids})) <> {len(movies)}
       OR (SELECT count(*) FROM catalogue_movie_genres WHERE movie_id IN ({ids})) <> {len(links)}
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
