"""TMDB v3 requests and validation. Used by the import and refresh commands."""
import asyncio
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import time

import httpx
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, field_validator


class ImportFailure(Exception):
    """A safe, actionable error without the request URL or API key."""


class Summary(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)
    id: int = Field(gt=0)
    title: str = Field(min_length=1)
    original_language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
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


class TVSummary(Summary):
    title: str = Field(min_length=1, validation_alias="name")
    release_date: date | None = Field(default=None, validation_alias="first_air_date")


class Season(BaseModel):
    id: int
    season_number: int = Field(ge=0)
    name: str
    episode_count: int = Field(ge=0)
    air_date: date | None = None
    poster_path: str | None = None

    @field_validator("air_date", mode="before")
    @classmethod
    def empty_date(cls, value):
        return value or None


class Series(BaseModel):
    creators: list[str] = Field(default_factory=list)
    number_of_seasons: int = Field(ge=0)
    number_of_episodes: int = Field(ge=0)
    last_air_date: date | None = None
    status: str
    type: str
    seasons: list[Season]

    @field_validator("last_air_date", mode="before")
    @classmethod
    def empty_date(cls, value):
        return value or None


class Person(BaseModel):
    name: str
    job: str = ""
    order: int = 0


class Credits(BaseModel):
    cast: list[Person] = Field(default_factory=list)
    crew: list[Person] = Field(default_factory=list)


class TranslationData(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str | None = Field(default=None, validation_alias=AliasChoices("title", "name"))
    overview: str | None = None
    tagline: str | None = None


class Translation(BaseModel):
    iso_639_1: str
    iso_3166_1: str
    data: TranslationData


class Translations(BaseModel):
    translations: list[Translation]


class Platform(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    provider_id: int = Field(gt=0)
    provider_name: str = Field(min_length=1)
    logo_path: str | None = None


ACCESS_TYPES = ("flatrate", "free", "ads", "rent", "buy")


class Market(BaseModel):
    model_config = ConfigDict(extra="forbid")
    link: str | None = None
    flatrate: list[Platform] = Field(default_factory=list)
    free: list[Platform] = Field(default_factory=list)
    ads: list[Platform] = Field(default_factory=list)
    rent: list[Platform] = Field(default_factory=list)
    buy: list[Platform] = Field(default_factory=list)


class WatchResults(BaseModel):
    results: dict[str, dict]


class DynamicDetails(BaseModel):
    original_language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    id: int
    popularity: float = Field(ge=0, allow_inf_nan=False)
    watch: WatchResults = Field(alias="watch/providers")


class FullDetails(DynamicDetails):
    translations: Translations
    origin_country: list[str]

    @field_validator("origin_country")
    @classmethod
    def validate_codes(cls, codes):
        if any(len(c) != 2 or not c.isascii() or not c.isalpha() or not c.isupper() for c in codes):
            raise ValueError("Invalid origin country")
        return sorted(set(codes))


class Details(FullDetails):
    runtime: int | None = Field(default=None, ge=0)
    tagline: str | None = None
    credits: Credits


class TVDetails(Details, Series):
    credits: Credits = Field(default_factory=Credits)
    created_by: list[Person]
    episode_run_time: list[int]
    last_episode_to_air: dict | None = None

    def series_data(self) -> Series:
        series = Series(**{key: getattr(self, key) for key in Series.model_fields})
        series.creators = list(dict.fromkeys(person.name for person in self.created_by))
        return series


class Metadata(BaseModel):
    original_language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    series: Series | None = None
    checked_at: datetime
    popularity: float
    market: Market
    polish: TranslationData | None = None
    origins: list[str] | None = None

    @classmethod
    def from_details(cls, data: DynamicDetails):
        try:
            market = Market.model_validate(data.watch.results.get("PL", {}))
        except ValidationError as error:
            fields = ", ".join(str(e["loc"][0]) for e in error.errors() if e["loc"])
            raise ImportFailure(f"Invalid PL availability for {data.id}: {fields}") from None
        result = cls(checked_at=datetime.now(timezone.utc), popularity=data.popularity, market=market,
                     original_language=data.original_language)
        if isinstance(data, TVDetails):
            result.series = data.series_data()
        if isinstance(data, FullDetails):
            result.origins = data.origin_country
            result.polish = next((t.data for t in data.translations.translations
                                  if t.iso_639_1 == "pl" and t.iso_3166_1 == "PL"), TranslationData())
        return result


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
    metadata: Metadata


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
    def __init__(self, client: httpx.AsyncClient, api_key: str, language: str, media_type: str = "movie"):
        self.media_type = media_type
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
                    if response.status_code == 404 and issubclass(schema, DynamicDetails):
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
        result = await self.get(f"genre/{self.media_type}/list", GenreList, language="en")
        return {g.id: g.name for g in result.genres}

    async def providers(self, region: str) -> dict[int, str]:
        result = await self.get(f"watch/providers/{self.media_type}", ProviderList, language="en-US", watch_region=region)
        return {p.provider_id: p.provider_name for p in result.results}

    async def discover(self, page: int, start: date | None, end: date,
                       sort_by: str = "popularity.desc", **filters) -> Page:
        tv = self.media_type == "tv"
        date_key = "first_air_date" if tv else "primary_release_date"
        dates = {f"{date_key}.lte": end.isoformat()}
        if not tv:
            filters["include_video"] = False
        if start:
            dates[f"{date_key}.gte"] = start.isoformat()
        result = await self.get(f"discover/{self.media_type}", Page, page=page, sort_by=sort_by,
                                include_adult=True, **dates, **filters)
        if result.page != page:
            raise ImportFailure(f"TMDB returned the wrong page for page {page}.")
        return result

    async def refresh(self, movie_id: int, dynamic: bool = False) -> Metadata:
        kind = "tv" if movie_id < 0 else "movie"
        schema = DynamicDetails if dynamic else (TVDetails if movie_id < 0 else FullDetails)
        data = await self.get(f"{kind}/{abs(movie_id)}", schema,
                              append_to_response="watch/providers" if dynamic else "translations,watch/providers")
        if data is None:
            raise ImportFailure(f"TMDB movie {movie_id}: HTTP 404")
        if data.id != abs(movie_id):
            raise ImportFailure(f"TMDB details do not match movie {movie_id}.")
        return Metadata.from_details(data)

    async def enrich(self, movie: Summary) -> Film | None:
        tv = self.media_type == "tv"
        details = await self.get(f"{self.media_type}/{movie.id}", TVDetails if tv else Details,
                                 append_to_response="credits,translations,watch/providers")
        if details is None:
            return None
        if details.id != movie.id:
            raise ImportFailure(f"TMDB details do not match movie {movie.id}.")
        directors = dict.fromkeys(p.name for p in details.credits.crew if p.job == "Director")
        runtime = details.runtime
        if isinstance(details, TVDetails):
            runtime = next((n for n in details.episode_run_time if n > 0),
                           (details.last_episode_to_air or {}).get("runtime"))
        actors = sorted(details.credits.cast, key=lambda p: p.order)[:3]
        metadata = Metadata.from_details(details)
        metadata.original_language = metadata.original_language or movie.original_language
        return Film(
            id=movie.id, title=movie.title, release_date=movie.release_date,
            rating=movie.vote_average, vote_count=movie.vote_count, popularity=details.popularity,
            metadata=metadata,
            genre_ids=list(dict.fromkeys(movie.genre_ids)), poster_path=movie.poster_path or "",
            backdrop_path=movie.backdrop_path or "", overview=movie.overview or "",
            runtime=runtime or None, tagline=details.tagline or "",
            director=", ".join(directors), cast=", ".join(p.name for p in actors),
        )
