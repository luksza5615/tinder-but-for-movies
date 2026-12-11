"""Interpret a movie request and build cards from Screenward's stdio MCP results."""

import asyncio
from datetime import date
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Literal

import httpx
from mcp import ClientSession, StdioServerParameters, stdio_client
from pydantic import AnyUrl, BaseModel, ConfigDict, Field, model_validator


ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger("uvicorn.error.screenward")
BUNDLED_NODE = (
    Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe"
    if os.name == "nt" else None
)
POSTER_PREFIX = "https://image.tmdb.org/t/p/w500"
MOVIE_ID = re.compile(r"^.+ \([^()\n]*\) - ID: ([1-9]\d*)\r?\nRating: ", re.MULTILINE)


class SearchError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class SearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=200)
    keyword: str | None = Field(default=None, min_length=1, max_length=100)
    genre: str | None = Field(default=None, min_length=1, max_length=40)
    year: int | None = Field(default=None, ge=1870, le=2199)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    min_rating: float | None = Field(default=None, ge=0, le=10)
    above: bool = False
    max_runtime: int | None = Field(default=None, ge=1, le=2000)
    sort_by: Literal["popularity.desc", "vote_average.desc", "release_date.desc", "release_date.asc"] | None = None
    limit: int = Field(default=10, ge=1, le=10)
    unsupported: bool = False

    @model_validator(mode="after")
    def check_combination(self):
        if self.above and self.min_rating is None:
            raise ValueError("An exclusive threshold needs a rating")
        return self

    def screenward_call(self) -> tuple[str, dict[str, str]]:
        text_search = self.title or self.keyword
        if self.unsupported or (self.title and self.keyword) or (text_search and (self.language or self.sort_by)):
            raise SearchError(422, "Try a title, a theme, or filters such as original language, year, genre and rating.")
        if self.title:
            return "search_movies", {"query": self.title}
        if self.keyword:
            return "search_by_keyword", {"keyword": self.keyword}
        filters = {"year": self.year, "genre": self.genre, "language": self.language,
                   "minRating": self.min_rating, "sortBy": self.sort_by}
        return "advanced_search", {key: str(value) for key, value in filters.items() if value is not None}

    def labels(self) -> list[str]:
        labels = [self.title, self.keyword, self.genre]
        if self.language:
            labels.append(f"Original language · {self.language.upper()}")
        if self.year:
            labels.append(str(self.year))
        if self.min_rating is not None:
            labels.append(f"TMDB {'>' if self.above else '≥'} {self.min_rating:g}/10")
        if self.max_runtime:
            labels.append(f"≤ {self.max_runtime} min")
        return [label for label in labels if label]

    def matches(self, movie: dict) -> bool:
        rating = movie["rating"]
        return (
            (self.year is None or movie["year"] == self.year)
            and (self.min_rating is None or (rating > self.min_rating if self.above else rating >= self.min_rating))
            and (self.max_runtime is None or (movie["runtime"] is not None and movie["runtime"] <= self.max_runtime))
            and (self.genre is None or self.genre.casefold() in {g.casefold() for g in movie["genres"]})
        )


PLANNER_PROMPT = """Interpret the user's movie request in any language by calling find_films.
Only set criteria the user requested. Use the English TMDB genre name (e.g. Science Fiction).
Use title for a named movie and keyword for a theme (translate themes into English).
For nationality adjectives such as "polskie filmy", use original language (ISO 639-1, pl).
Explicit production country, streaming region and dubbing are different and unsupported.
"Powyżej 7" / "above 7" means min_rating 7 and above true. "At least 7" is inclusive.
max_runtime is inclusive in whole minutes. limit is at most 10.
Title or keyword can be combined with year, genre, rating and runtime, but not with each
other, language or a requested sort. Mark unsupported for non-movie questions or any
constraint you cannot represent. Never invent movie titles to answer a discovery request."""


async def interpret(query: str, api_key: str) -> SearchPlan:
    model = os.getenv("OPENROUTER_MODEL", "").strip() or "openrouter/free"
    if model != "openrouter/free" and not model.endswith(":free"):
        raise SearchError(503, "Set OPENROUTER_MODEL to openrouter/free or a model ID ending in :free.")
    function = {
        "name": "find_films",
        "description": "Find movies matching the requested criteria.",
        "parameters": SearchPlan.model_json_schema(),
    }
    messages = [
        {"role": "system", "content": f"{PLANNER_PROMPT}\nToday's date is {date.today().isoformat()}."},
        {"role": "user", "content": query},
    ]
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "provider": {"require_parameters": True},
                    "messages": messages,
                    "tools": [{"type": "function", "function": function}],
                    "tool_choice": {"type": "function", "function": {"name": "find_films"}},
                },
            )
            logger.info("Film search OpenRouter response (status=%d)", response.status_code)
            if response.status_code == 429:
                raise SearchError(429, "OpenRouter's free model rate limit was reached. Try again later.")
            response.raise_for_status()
            call = response.json()["choices"][0]["message"]["tool_calls"][0]["function"]
            if call["name"] != "find_films":
                raise ValueError("Unexpected tool")
            return SearchPlan.model_validate_json(call["arguments"])
    except httpx.TimeoutException as exc:
        logger.warning("Film search OpenRouter timed out")
        raise SearchError(504, "The language model timed out. Try your search again.") from exc
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as exc:
        logger.warning("Film search OpenRouter failed (error=%s)", type(exc).__name__)
        raise SearchError(502, "The language model could not interpret this search. Check its configuration or try again.") from exc


class MovieResource(BaseModel):
    title: str = Field(min_length=1)
    rating: float = Field(ge=0, le=10)
    releaseDate: str | None = None
    runtime: str | None = None
    genres: str | None = None
    overview: str | None = None
    director: str | None = None
    cast: list[str] | None = None
    posterUrl: str | None = None

    def card(self, movie_id: int) -> dict:
        runtime = re.fullmatch(r"(\d+) min", self.runtime or "")
        year = re.match(r"^(\d{4})", self.releaseDate or "")
        poster = (self.posterUrl or "").removeprefix(POSTER_PREFIX)
        return {"id": movie_id, "title": self.title, "rating": self.rating,
                "year": int(year[1]) if year else None, "runtime": int(runtime[1]) if runtime else None,
                "genres": [g.strip() for g in (self.genres or "").split(",") if g.strip()],
                "overview": self.overview or "", "director": self.director or "", "cast": ", ".join(self.cast or []),
                "poster": poster if re.fullmatch(r"/[\w.-]+", poster) else "",
                "tagline": "", "backdrop": "", "color": "#38464a", "source": "screenward"}


async def matching_cards(session: ClientSession, plan: SearchPlan, name: str, arguments: dict) -> list[dict]:
    logger.info("Screenward MCP calling tool (tool=%s)", name)
    result = await session.call_tool(name, arguments)
    if result.isError:
        logger.warning("Screenward MCP tool returned an error (tool=%s)", name)
        raise ValueError("Screenward tool failed")
    listing = "\n".join(item.text for item in result.content if item.type == "text")
    ids = list(dict.fromkeys(int(match) for match in MOVIE_ID.findall(listing)))
    if not ids and not listing.startswith(("Found 0 movies", "No keywords found")):
        logger.warning("Screenward MCP returned an unrecognized listing (tool=%s)", name)
        raise ValueError("Unrecognized Screenward search result")

    async def read_card(movie_id: int):
        uri = AnyUrl(f"tmdb:///movie/{movie_id}")
        response = await session.read_resource(uri)
        for item in response.contents:
            if item.uri == uri and hasattr(item, "text"):
                return MovieResource.model_validate_json(item.text).card(movie_id)
        raise ValueError("Missing Screenward movie resource")

    logger.info("Screenward MCP reading movie resources (count=%d)", min(len(ids), 10))
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(read_card(movie_id)) for movie_id in ids[:10]]
    cards = (task.result() for task in tasks)
    return [card for card in cards if plan.matches(card)][:plan.limit]


def screenward_server(tmdb_key: str) -> StdioServerParameters:
    override = os.getenv("SCREENWARD_ENTRYPOINT")
    runtime = ROOT / ".cache" / "screenward"
    legacy = ROOT / ".cache" / "screenward-source" / "dist" / "index.js"
    entrypoint = runtime / "dist" / "index.js"
    if override:
        entrypoint = (ROOT / override).resolve()
    elif not runtime.exists() and legacy.is_file():
        entrypoint = legacy
    node = shutil.which("node")
    if node is None and BUNDLED_NODE and BUNDLED_NODE.is_file():
        node = str(BUNDLED_NODE)
    if node is None:
        logger.error("Screenward unavailable: Node.js executable missing from PATH")
        raise SearchError(503, "Film search needs Node.js 22.12 or newer. Install it on the backend PATH and restart the backend.")
    if not entrypoint.is_file():
        logger.error("Screenward unavailable: missing entrypoint %s", entrypoint)
        raise SearchError(503, "Screenward's server file is missing. Build Screenward as described in the README or set SCREENWARD_ENTRYPOINT to its built dist/index.js.")
    return StdioServerParameters(
        command=str(Path(node).resolve()), args=[str(entrypoint)], cwd=entrypoint.parent,
        env={"TMDB_API_KEY": tmdb_key},
    )


def _error_types(exc: BaseException) -> set[str]:
    if isinstance(exc, BaseExceptionGroup):
        return {name for nested in exc.exceptions for name in _error_types(nested)}
    return {type(exc).__name__}


async def search_movies(query: str) -> dict:
    api_key, tmdb_key = os.getenv("OPENROUTER_API_KEY"), os.getenv("TMDB_API_KEY")
    if not api_key or not tmdb_key:
        missing = [name for name in ("OPENROUTER_API_KEY", "TMDB_API_KEY") if not os.getenv(name)]
        logger.warning("Film search unavailable: missing %s", ", ".join(missing))
        raise SearchError(503, f"To enable film search, set {' and '.join(missing)} in the backend environment.")
    server = screenward_server(tmdb_key)
    logger.info("Film search requesting OpenRouter plan")
    plan = await interpret(query, api_key)
    name, arguments = plan.screenward_call()
    stage = "spawn"
    logger.info("Starting Screenward MCP over stdio (node=%s, entrypoint=%s)", server.command, server.args[0])
    try:
        # Upstream errors can contain TMDB URLs with API keys in the query string.
        with open(os.devnull, "w") as errlog:
            async with asyncio.timeout(30), stdio_client(server, errlog=errlog) as streams, ClientSession(*streams) as session:
                stage = "initialize"
                logger.info("Screenward MCP process started, initializing session")
                await session.initialize()
                logger.info("Screenward MCP initialized")
                stage = name
                movies = await matching_cards(session, plan, name, arguments)
                stage = "shutdown"
    except TimeoutError as exc:
        logger.warning("Screenward MCP timed out (stage=%s)", stage)
        raise SearchError(504, "Screenward timed out. Try your search again.") from exc
    except Exception as exc:
        logger.error("Screenward MCP failed (stage=%s, errors=%s)", stage, ", ".join(sorted(_error_types(exc))))
        raise SearchError(502, "Screenward could not retrieve these films. Check its connection and TMDB key.") from exc
    logger.info("Screenward MCP search complete (movies=%d)", len(movies))
    return {"filters": plan.labels(), "movies": movies}
