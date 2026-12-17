import asyncio
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from backend.tmdb import ImportFailure, TMDB
from scripts.import_catalogue import Snapshot, download


def summary(key):
    return {"id": key, "title": f"Film {key}", "genre_ids": [878, 878], "release_date": "",
            "poster_path": None, "vote_average": 7.25, "vote_count": 40, "popularity": 42.5}


def details(key):
    return {"id": key, "runtime": 0, "tagline": None, "credits": {
        "crew": [{"job": "Writer", "name": "W"}, {"job": "Director", "name": "D"}],
        "cast": [{"order": i, "name": f"Actor {i}"} for i in [3, 0, 1, 2]],
    }}


async def fetch(handler, snapshot, checkpoint=None):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await download(TMDB(client, "private-key", snapshot.language), snapshot, checkpoint)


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
            assert params["include_adult"] == params["include_video"] == "false"
            assert params["sort_by"] == "popularity.desc"
            page = int(params["page"])
            if requests.count(path) == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            records = ([summary(1), summary(1), {}, {**summary(3), "adult": True}]
                       if page == 1 else [summary(1), summary(2)])
            return httpx.Response(200, json={"page": page, "total_pages": 2, "results": records})
        assert params["append_to_response"] == "credits"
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
    from scripts import import_catalogue as importer

    async def download_stub(api, snapshot, checkpoint):
        assert checkpoint is None

    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setenv("TMDB_API_KEY", "dummy")
    monkeypatch.setattr(importer, "download", download_stub)
    monkeypatch.setattr(importer.Base.metadata, "create_all", lambda *args: pytest.fail("database write"))
    monkeypatch.setattr("sys.argv", ["import_catalogue", "--limit", "3", "--dry-run"])
    importer.main()
    assert not list(tmp_path.iterdir())
