"""TMDB v3 requests and validation. Only the offline importer calls these endpoints."""
import asyncio
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import time

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class ImportFailure(Exception):
    """A safe, actionable error without the request URL or API key."""


class Summary(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)
    id: int = Field(gt=0)
    title: str = Field(min_length=1)
    release_date: date | None = None
    vote_average: float = Field(ge=0, le=10)
    vote_count: int = Field(ge=0)
    popularity: float = Field(ge=0)
    genre_ids: list[int]
    poster_path: str | None = None
    backdrop_path: str | None = None
    overview: str | None = None
    adult: bool = False
    video: bool = False

    @field_validator("release_date", mode="before")
    @classmethod
    def empty_date(cls, value):
        return None if value == "" else value


class Person(BaseModel):
    name: str
    job: str = ""
    order: int = 0


class Credits(BaseModel):
    cast: list[Person] = Field(default_factory=list)
    crew: list[Person] = Field(default_factory=list)


class Details(BaseModel):
    id: int
    runtime: int | None = Field(default=None, ge=0)
    tagline: str | None = None
    credits: Credits


class Film(BaseModel):
    id: int = Field(gt=0)
    title: str = Field(min_length=1)
    release_date: date | None
    rating: float = Field(ge=0, le=10)
    vote_count: int
    popularity: float
    genre_ids: list[int]
    poster_path: str
    backdrop_path: str
    overview: str
    runtime: int | None
    tagline: str
    director: str
    cast: str


class GenreInfo(BaseModel):
    id: int = Field(gt=0)
    name: str = Field(min_length=1)


class GenreList(BaseModel):
    genres: list[GenreInfo] = Field(min_length=1)


class Provider(BaseModel):
    provider_id: int = Field(gt=0)
    provider_name: str


class ProviderList(BaseModel):
    results: list[Provider]


class Page(BaseModel):
    page: int
    total_pages: int = Field(ge=0)
    results: list[dict]


def retry_delay(value: str | None, attempt: int) -> float:
    if value:
        try:
            if value.isdigit():
                return int(value)
            return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return 2 ** attempt


class TMDB:
    def __init__(self, client: httpx.AsyncClient, api_key: str, language: str):
        self.client = client
        self.api_key = api_key
        self.language = language
        self._slots = asyncio.Semaphore(5)
        self._clock = asyncio.Lock()
        self._next_request = 0.0

    async def get(self, path: str, schema: type[BaseModel], **params):
        for attempt in range(5):
            delay = 2 ** attempt
            async with self._slots:
                # Space out all requests, including concurrent movie detail lookups.
                async with self._clock:
                    while self._next_request > time.monotonic():
                        await asyncio.sleep(self._next_request - time.monotonic())
                    self._next_request = time.monotonic() + 0.1
                try:
                    response = await self.client.get(
                        f"https://api.themoviedb.org/3/{path}",
                        params={"api_key": self.api_key, "language": self.language, **params},
                    )
                except httpx.TransportError as error:
                    reason = type(error).__name__
                else:
                    if response.status_code == 200:
                        try:
                            return schema.model_validate_json(response.content)
                        except ValidationError:
                            raise ImportFailure(f"Invalid TMDB response for {path}") from None
                    reason = f"HTTP {response.status_code}"
                    if response.status_code == 404 and schema is Details:
                        return None  # The film was removed between discovery and enrichment.
                    if response.status_code != 429 and response.status_code < 500:
                        raise ImportFailure(f"TMDB {path}: {reason}. Check credentials and parameters.")
                    delay = retry_delay(response.headers.get("Retry-After"), attempt)
                    if response.status_code == 429:
                        self._next_request = max(self._next_request, time.monotonic() + delay)
            if attempt < 4:
                await asyncio.sleep(delay)
        raise ImportFailure(f"TMDB {path}: {reason} after five attempts.")

    async def genres(self) -> dict[int, str]:
        result = await self.get("genre/movie/list", GenreList, language="en")
        return {g.id: g.name for g in result.genres}

    async def providers(self, region: str) -> dict[int, str]:
        result = await self.get("watch/providers/movie", ProviderList, language="en-US", watch_region=region)
        return {p.provider_id: p.provider_name for p in result.results}

    async def discover(self, page: int, start: date | None, end: date,
                       sort_by: str = "popularity.desc", **filters) -> Page:
        dates = {"primary_release_date.lte": end.isoformat()}
        if start:
            dates["primary_release_date.gte"] = start.isoformat()
        result = await self.get("discover/movie", Page, page=page, sort_by=sort_by,
                                include_adult=True, include_video=False, **dates, **filters)
        if result.page != page:
            raise ImportFailure(f"TMDB returned the wrong page for page {page}.")
        return result

    async def enrich(self, movie: Summary) -> Film | None:
        details = await self.get(f"movie/{movie.id}", Details, append_to_response="credits")
        if details is None:
            return None
        if details.id != movie.id:
            raise ImportFailure(f"TMDB details do not match movie {movie.id}.")
        directors = dict.fromkeys(p.name for p in details.credits.crew if p.job == "Director")
        actors = sorted(details.credits.cast, key=lambda p: p.order)[:3]
        return Film(
            id=movie.id, title=movie.title, release_date=movie.release_date,
            rating=movie.vote_average, vote_count=movie.vote_count, popularity=movie.popularity,
            genre_ids=list(dict.fromkeys(movie.genre_ids)), poster_path=movie.poster_path or "",
            backdrop_path=movie.backdrop_path or "", overview=movie.overview or "",
            runtime=details.runtime or None, tagline=details.tagline or "",
            director=", ".join(directors), cast=", ".join(p.name for p in actors),
        )
