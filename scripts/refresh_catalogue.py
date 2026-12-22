"""Refresh existing catalogue IDs without rediscovering or activating movies."""
import argparse
import asyncio
from collections import Counter
import hashlib
import json
import logging
import os

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.db import ROOT, CatalogueMovie as Movie, MovieVodMarket, SessionLocal, engine
from backend.enrichment import refresh_rows
from backend.schema import require_current_schema
from backend.tmdb import ACCESS_TYPES, ImportFailure, TMDB


def selection(args):
    query = select(Movie.id).order_by(Movie.id)
    if args.movie_id:
        query = query.where(Movie.id == args.movie_id)
    if args.missing_only:
        checked = select(MovieVodMarket.movie_id).where(MovieVodMarket.market == "PL")
        query = query.where(Movie.metadata_checked_at.is_(None) | Movie.popularity_checked_at.is_(None)
                            | Movie.original_language.is_(None) | Movie.id.not_in(checked))
    with SessionLocal() as db:
        return list(db.scalars(query.limit(args.limit)))


def save(path, options, pending, counts):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(options=options, pending=pending, counts=counts)), encoding="utf-8")
    tmp.replace(path)


async def run(args):
    require_current_schema(engine)
    key = os.getenv("TMDB_API_KEY", "").strip()
    if not key:
        raise ImportFailure("Set TMDB_API_KEY.")
    target = hashlib.sha256(engine.url.render_as_string(hide_password=True).encode()).hexdigest()[:16]
    path = ROOT / ".cache" / f"refresh-{target}.json"
    options = [args.missing_only, args.dynamic, args.limit, args.movie_id]
    counts = Counter()
    if args.resume:
        state = json.loads(path.read_text(encoding="utf-8"))
        if state["options"] != options:
            raise ImportFailure("Resume with the original options.")
        ids = state["pending"]
        counts.update(state["counts"])
    else:
        ids = selection(args)
        if not args.dry_run:
            save(path, options, ids, counts)
    failed = []
    async with httpx.AsyncClient(timeout=20) as client:
        api = TMDB(client, key, "en-US")
        for start in range(0, len(ids), 20):
            batch = ids[start:start + 20]
            responses = await asyncio.gather(*(api.refresh(i, args.dynamic) for i in batch),
                                             return_exceptions=True)
            valid = {}
            for i, data in zip(batch, responses):
                if isinstance(data, ImportFailure):
                    print(f"{i}: {data}", flush=True)
                    failed.append(i)
                    continue
                if isinstance(data, BaseException):
                    raise data
                valid[i] = data
                counts["checked"] += 1
                available = any(getattr(data.market, kind) for kind in ACCESS_TYPES)
                counts["vod_PL" if available else "no_offers_PL"] += 1
                if data.polish is not None:
                    for field, value in data.polish.model_dump().items():
                        counts[field + "_pl"] += bool(value)
                    counts["origin"] += bool(data.origins)
            if not args.dry_run:
                if valid:
                    with SessionLocal.begin() as db:
                        counts["retained_texts"] += refresh_rows(db, valid, args.missing_only)
                save(path, options, failed + ids[start + len(batch):], counts)
            print(f"{start + len(batch)}/{len(ids)} {dict(counts)} failed={len(failed)}", flush=True)
            if not valid:
                raise ImportFailure("Entire batch failed. Check TMDB access before retrying.")
    if failed:
        raise ImportFailure(f"Failed IDs: {failed}. Retry with --resume." if not args.dry_run
                            else f"Failed IDs: {failed}.")
    if not args.dry_run:
        path.unlink(missing_ok=True)
    if not ids:
        print("No matching films.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dynamic", action="store_true", help="Only popularity and Polish VOD")
    mode.add_argument("--missing-only", action="store_true", help="Only films with unchecked sections")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true")
    action.add_argument("--resume", action="store_true")
    parser.add_argument("--movie-id", type=int)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.movie_id == 0 or (args.limit is not None and args.limit <= 0):
        parser.error("Use a nonzero catalogue ID and a positive limit.")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        asyncio.run(run(args))
    except (ImportFailure, RuntimeError, OSError, ValueError) as error:
        parser.exit(1, f"Refresh failed: {error}\n")
    except SQLAlchemyError as error:
        parser.exit(1, f"Database error: {type(error).__name__}. Check DATABASE_URL and permissions.\n")


if __name__ == "__main__":
    main()
