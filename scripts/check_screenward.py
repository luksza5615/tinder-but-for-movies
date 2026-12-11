"""Verify the installed Screenward stdio server without contacting TMDB."""

import asyncio
import logging

from backend.movie_search import SearchError, verify_screenward


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        asyncio.run(verify_screenward())
    except SearchError as exc:
        raise SystemExit(str(exc)) from exc
