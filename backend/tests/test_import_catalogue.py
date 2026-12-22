import asyncio
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import sessionmaker

from backend.db import CatalogueMovie, database_engine
from backend.tmdb import ImportFailure, TMDB
from scripts import import_catalogue as importer
from scripts.import_catalogue import Filters, Snapshot, download


def summary(key):
    return {"id": key, "title": f"Film {key}", "genre_ids": [878, 878], "release_date": "",
            "poster_path": None, "vote_average": 7.25, "vote_count": 40, "popularity": 42.5}


def details(key):
    return {"id": key, "popularity": 14, "original_language": "en", "origin_country": ["PL", "DE"],
            "translations": {"translations": [{"iso_639_1": "pl", "iso_3166_1": "PL",
                                               "data": {"title": "Polski", "overview": "Opis"}}]},
            "watch/providers": {"results": {"PL": {"rent": [{"provider_id": 8, "provider_name": "Example"}]}}},
            "runtime": 0, "tagline": None, "credits": {
        "crew": [{"job": "Writer", "name": "W"}, {"job": "Director", "name": "D"}],
        "cast": [{"order": i, "name": f"Actor {i}"} for i in [3, 0, 1, 2]],
    }}


async def fetch(handler, snapshot, checkpoint=None):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await download(TMDB(client, "private-key", snapshot.language), snapshot, checkpoint)


def test_multiple_original_languages_share_limit_and_resume(tmp_path):
    checkpoint = tmp_path / "languages.json"
    data = Snapshot(limit=2, language="en-US", genres={878: "Sci-Fi"},
                    filters=Filters(original_language="en|pl"))
    calls = []

    def respond(request):
        path, params = request.url.path, request.url.params
        if path == "/3/discover/movie":
            assert "with_original_language" not in params
            page = int(params["page"])
            calls.append(page)
            if calls == [1, 2]:
                return httpx.Response(401)
            rows = {1: [(1, "fr")], 2: [(2, "pl"), (3, "de"), (4, "en"), (5, "pl")]}
            return httpx.Response(200, json={"page": page, "total_pages": 2, "results": [
                dict(summary(i), original_language=lang) for i, lang in rows[page]]})
        assert path in ("/3/movie/2", "/3/movie/4")
        return httpx.Response(200, json=details(int(path.rsplit("/", 1)[1])))

    with pytest.raises(ImportFailure, match="401"):
        asyncio.run(fetch(respond, data, checkpoint))
    resumed = Snapshot.model_validate_json(checkpoint.read_bytes())
    asyncio.run(fetch(respond, resumed, checkpoint))
    assert calls == [1, 2, 2]
    assert list(resumed.films) == [2, 4]


def test_tv_import_and_refresh(tmp_path, caplog):
    def respond(request):
        path = request.url.path
        if path == "/3/genre/tv/list":
            return httpx.Response(200, json={"genres": [{"id": 18, "name": "Drama"}]})
        if path == "/3/discover/tv":
            assert "first_air_date.lte" in request.url.params
            assert "with_original_language" not in request.url.params
            return httpx.Response(200, json={"page": 1, "total_pages": 1, "results": [
                dict(summary(2), name="Excluded", original_language="de", genre_ids=[18]),
                dict(summary(2942), name="Unknown genre", original_language="en", genre_ids=[18, 999]),
                dict(id=1, original_language="pl", genre_ids=[18], name="Show", first_air_date="2021-12-01",
                     vote_average=8, vote_count=10, popularity=10)]})
        assert path == "/3/tv/1"
        record = dict(details(1), created_by=[{"name": "Writer"}], episode_run_time=[],
                      last_episode_to_air={"runtime": 44}, number_of_episodes=8, number_of_seasons=1,
                      seasons=[dict(id=2, season_number=0, episode_count=1, name="Specials", air_date="")],
                      type="Miniseries", status="Ended", last_air_date="2022-01-01")
        record["translations"]["translations"][0]["data"] = {"name": "Serial"}
        return httpx.Response(200, json=record)

    async def run():
        snapshot = Snapshot(media_type="tv", language="en-US", limit=1,
                            filters=Filters(original_language="en|pl"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            api = TMDB(client, "key", "en-US", "tv")
            checkpoint = tmp_path / "tv.json"
            await download(api, snapshot, checkpoint)
            saved = Snapshot.model_validate_json(checkpoint.read_bytes())
            assert saved.rejected == 1 and set(saved.films) == {1}
            assert "Skipping TMDB tv 2942: unknown genre IDs [999]" in caplog.text
            movie = saved.films[1]
            assert movie.title == "Show" and movie.release_date.year == 2021
            assert movie.runtime == 44 and movie.director == "D"
            assert movie.metadata.series.creators == ["Writer"]
            assert movie.metadata.polish.title == "Serial"
            assert movie.metadata.series.seasons[0].air_date is None
            assert (await api.refresh(-1)).series == movie.metadata.series
            importer.write_catalogue_sql(tmp_path / "tv.sql", *importer.catalogue_rows(snapshot))
            assert "Specials" in (tmp_path / "tv.sql").read_text(encoding="utf-8")

    asyncio.run(run())


def test_discovery_parameters_retry_enrichment_and_deduplication():
    requests = []

    def respond(request):
        path, params = request.url.path, request.url.params
        assert params["api_key"] == "private-key"
        requests.append(path)
        if path == "/3/genre/movie/list":
            assert params["language"] == "en"
            return httpx.Response(200, json={"genres": [{"id": 878, "name": "Science Fiction"}]})
        assert params["language"] == "pl-PL"
        if path == "/3/discover/movie":
            assert params["primary_release_date.lte"] == "2026-03-04"
            assert params["include_adult"] == "true" and params["include_video"] == "false"
            assert params["sort_by"] == "popularity.desc"
            page = int(params["page"])
            if requests.count(path) == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            records = ([{**summary(1), "adult": True}, summary(1), {}, {**summary(3), "video": True}]
                       if page == 1 else [summary(1), summary(2)])
            return httpx.Response(200, json={"page": page, "total_pages": 2, "results": records})
        assert params["append_to_response"] == "credits,translations,watch/providers"
        return httpx.Response(200, json=details(int(path.rsplit("/", 1)[1])))

    data = Snapshot(limit=2, language="pl-PL", periods=[(None, date(2026, 3, 4))])
    asyncio.run(fetch(respond, data))
    assert requests.count("/3/movie/1") == requests.count("/3/movie/2") == 1
    assert data.duplicates == data.rejected == 2
    assert data.genres == {878: "Science Fiction"}
    movie = data.films[1]
    assert movie.runtime is None and movie.release_date is None
    assert movie.poster_path == movie.tagline == movie.overview == ""
    assert movie.cast == "Actor 0, Actor 1, Actor 2" and movie.director == "D"
    assert movie.genre_ids == [878] and movie.rating == 7.25


def test_resume_failed_page_without_downloading_successful_details_twice(tmp_path):
    checkpoint = tmp_path / "progress.json"
    data = Snapshot(limit=2, language="en-US", genres={878: "Science Fiction"})
    calls = []

    def respond(request):
        path = request.url.path
        calls.append(path)
        if path == "/3/discover/movie":
            return httpx.Response(200, json={"results": [summary(1), summary(2)], "page": 1, "total_pages": 1})
        if path == "/3/movie/2" and calls.count(path) == 1:
            return httpx.Response(401)
        return httpx.Response(200, json=details(int(path.rsplit("/", 1)[1])))

    with pytest.raises(ImportFailure, match="401") as error:
        asyncio.run(fetch(respond, data, checkpoint))
    assert "private-key" not in str(error.value) + checkpoint.read_text(encoding="utf-8")
    resumed = Snapshot.model_validate_json(checkpoint.read_bytes())
    assert set(resumed.films) == {1}
    asyncio.run(fetch(respond, resumed, checkpoint))
    assert set(resumed.films) == {1, 2}
    assert calls.count("/3/movie/1") == 1 and calls.count("/3/movie/2") == 2


def test_unknown_genres_skip_to_next_page():
    data = Snapshot(limit=1, language="en-US", genres={878: "Science Fiction"})

    def respond(request):
        if request.url.path.endswith("/discover/movie"):
            page = int(request.url.params["page"])
            record = dict(summary(1), genre_ids=[999]) if page == 1 else summary(2)
            return httpx.Response(200, json={"results": [record], "page": page, "total_pages": 2})
        assert request.url.path == "/3/movie/2"
        return httpx.Response(200, json=details(2))

    asyncio.run(fetch(respond, data))
    assert set(data.films) == {2} and data.rejected == 1


def test_missing_details_use_next_film_on_same_page():
    data = Snapshot(limit=1, language="en-US", genres={878: "Science Fiction"})

    def respond(request):
        if request.url.path.endswith("/discover/movie"):
            return httpx.Response(200, json={"results": [summary(1), summary(2)], "page": 1, "total_pages": 1})
        if request.url.path.endswith("/movie/1"):
            return httpx.Response(404)
        return httpx.Response(200, json=details(2))

    asyncio.run(fetch(respond, data))
    assert set(data.films) == {2} and data.rejected == 1


def test_partial_results_never_satisfy_requested_limit():
    data = Snapshot(limit=2, language="en-US", genres={878: "Science Fiction"})

    def respond(request):
        if request.url.path.endswith("/discover/movie"):
            return httpx.Response(200, json={"results": [summary(1)], "page": 1, "total_pages": 1})
        return httpx.Response(404)

    with pytest.raises(ImportFailure, match="Only 0 of 2"):
        asyncio.run(fetch(respond, data))


def test_page_cap_splits_into_disjoint_intervals():
    end = date(2026, 5, 6)
    data = Snapshot(limit=10001, language="en-US", next_page=500, periods=[(None, end)])
    data.advance(800)
    assert data.next_page == 1
    earlier, later = data.periods
    assert earlier[0] is None and later[1] == end and later[0] == earlier[1] + timedelta(days=1)


def test_checkpoint_retries_a_transient_windows_file_lock(monkeypatch, tmp_path):
    replace = Path.replace
    calls = []

    def flaky_replace(source, dest):
        calls.append(dest)
        if len(calls) == 1:
            raise PermissionError
        return replace(source, dest)

    monkeypatch.setattr(Path, "replace", flaky_replace)
    data = Snapshot(limit=1, language="en-US")
    path = tmp_path / "data.json"
    data.save(path)
    assert len(calls) == 2 and Snapshot.model_validate_json(path.read_bytes()) == data


def test_dry_run_never_opens_database(monkeypatch, tmp_path):
    async def download_stub(api, snapshot, checkpoint):
        assert checkpoint is None

    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setenv("TMDB_API_KEY", "dummy")
    monkeypatch.setattr(importer, "download", download_stub)
    monkeypatch.setattr(importer, "require_current_schema", lambda *args: pytest.fail("database write"))
    monkeypatch.setattr("sys.argv", ["import_catalogue", "--limit", "3", "--dry-run"])
    importer.main()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("sql_only", [True, False])
def test_filtered_cli_exports_only_current_batch(monkeypatch, tmp_path, sql_only, migrate):
    output = tmp_path / "exports" / "new.sql"
    local = tmp_path / "local.db"
    engine = database_engine(f"sqlite:///{local}")
    sessions = sessionmaker(engine)
    monkeypatch.setattr(importer, "engine", engine)
    monkeypatch.setattr(importer, "SessionLocal", sessions)
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setenv("TMDB_API_KEY", "dummy")
    key = 1

    def respond(request):
        path, params = request.url.path, request.url.params
        if path.endswith("/genre/movie/list"):
            return httpx.Response(200, json={"genres": [{"id": 878, "name": "Science Fiction"},
                {"id": 18, "name": "Drama"}, {"id": 27, "name": "Horror"}]})
        if path.endswith("/watch/providers/movie"):
            assert params["watch_region"] == "PL"
            return httpx.Response(200, json={"results": [{"provider_id": 8, "provider_name": "Netflix"}]})
        if path.endswith("/discover/movie"):
            expected = {
                "primary_release_date.gte": "2021-01-01", "primary_release_date.lte": "2021-12-31",
                "with_genres": "878|18", "without_genres": "27", "vote_average.gte": "6.5",
                "vote_count.gte": "0", "with_runtime.lte": "150", "with_original_language": "en",
                "with_origin_country": "US", "sort_by": "vote_average.desc", "region": "PL",
                "watch_region": "PL", "with_watch_providers": "8",
            }
            assert dict(params).items() >= expected.items()
            movie = {**summary(key), "release_date": "2021-05-01", "overview": "O'Brien"}
            return httpx.Response(200, json={"results": [movie], "page": 1, "total_pages": 1})
        return httpx.Response(200, json=details(key))

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    args = ["import_catalogue", "--year", "2021", "--genres", "sci-fi|18", "--exclude-genres", "Horror",
            "--min-rating", "6.5", "--min-votes", "0", "--max-runtime", "150", "--original-language", "EN",
            "--country", "us", "--sort-by", "vote_average.desc", "--region", "pl", "--providers", "netflix"]
    if not sql_only:
        migrate(engine)
        monkeypatch.setattr("sys.argv", args)
        importer.main()
    key = 2
    monkeypatch.setattr("sys.argv", args + ["--sql", str(output)] + (["--sql-only"] if sql_only else []))
    importer.main()
    script = output.read_text(encoding="utf-8")
    assert "Film 2" in script and "Film 1" not in script and "O''Brien" in script
    assert "Polski" in script and "Example" in script and "catalogue_movie_vod_offers" in script
    assert "WHERE movie_id IN (2)" in script and "2021-05-01" in script
    assert not (tmp_path / ".cache/tmdb-import.json").exists()
    if sql_only:
        assert not local.exists()
    else:
        with sessions() as db:
            assert db.get(CatalogueMovie, 2).title_pl == "Polski"
            assert db.get(CatalogueMovie, 1).active and db.get(CatalogueMovie, 2).active
    engine.dispose()


def test_year_range_and_resume_filters(monkeypatch, tmp_path):
    filters = Filters(year_from=2010, year_to=2024)
    assert filters.period(date(2024, 6, 1)) == (date(2010, 1, 1), date(2024, 6, 1))
    data = Snapshot(limit=1000, language="en-US", filters=filters, sql_only=True)
    data.save(tmp_path / ".cache/tmdb-import.json")
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setenv("TMDB_API_KEY", "dummy")
    monkeypatch.setattr("sys.argv", ["import_catalogue", "--resume", "--dry-run", "--year", "2020"])
    with pytest.raises(SystemExit, match="filters"):
        importer.main()
    monkeypatch.setattr("sys.argv", ["import_catalogue", "--resume"])
    with pytest.raises(SystemExit, match="SQL-only"):
        importer.main()


@pytest.mark.parametrize("args", [
    "--year 2022 --year-to 2024", "--year-from 2020 --year-to 2019", "--providers 8",
    "--min-votes -1", "--min-rating 11", "--max-runtime 0", "--country USA", "--region 12",
    "--original-language en-US", "--sort-by invalid", "--sql-only", "--sql x.sql --dry-run", "--sql x.db",
    "--original-language en,pl", "--original-language en||pl", "--original-language en|",
])
def test_invalid_cli_options_fail_before_download(monkeypatch, args):
    monkeypatch.setattr("sys.argv", ["import_catalogue", *args.split()])
    with pytest.raises(SystemExit) as exc:
        importer.main()
    assert exc.value.code == 2
