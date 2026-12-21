import asyncio
from argparse import Namespace

import httpx
import pytest
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from backend.catalogue import movie_cards
from backend.db import CatalogueMovie, MovieVodMarket, database_engine
from backend.tmdb import ImportFailure, Summary, TMDB
from backend.tests.test_import_catalogue import details, summary
from scripts import refresh_catalogue as refresh
from scripts.import_catalogue import Snapshot, publish


@pytest.fixture
def catalogue(tmp_path, migrate, monkeypatch):
    engine = database_engine(f"sqlite:///{tmp_path / 'refresh.db'}")
    migrate(engine)
    sessions = sessionmaker(engine)
    monkeypatch.setattr(refresh, "engine", engine)
    monkeypatch.setattr(refresh, "SessionLocal", sessions)
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    monkeypatch.setenv("TMDB_API_KEY", "dummy")
    payloads = {i: details(i) for i in [1, 2]}
    available = payloads[1]["watch/providers"]["results"]["PL"]
    available["buy"] = available["rent"] * 2
    calls = []

    def respond(request):
        key = int(request.url.path.split("/")[-1])
        calls.append((key, request.url.params["append_to_response"]))
        return httpx.Response(200, json=payloads[key]) if key in payloads else httpx.Response(404)

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))

    async def download():
        async with httpx.AsyncClient() as conn:
            api = TMDB(conn, "dummy", "en-US")
            return {i: await api.enrich(Summary.model_validate(summary(i))) for i in payloads}

    batch = Snapshot(limit=2, language="en-US", films=asyncio.run(download()), genres={878: "Sci-Fi"})
    with sessions.begin() as db:
        publish(db, batch)
        publish(db, batch)
        db.get(CatalogueMovie, 2).active = False
        db.add(MovieVodMarket(movie_id=1, market="DE", checked_at=batch.films[1].metadata.checked_at))
    calls.clear()
    yield sessions, payloads, calls
    engine.dispose()


def run(**options):
    args = dict(dynamic=False, missing_only=False, limit=None, movie_id=None, dry_run=False, resume=False)
    asyncio.run(refresh.run(Namespace(**(args | options))))


def test_refresh_market_and_keep_text(catalogue):
    sessions, payloads, calls = catalogue
    run(missing_only=True)
    assert not calls
    with sessions() as db:
        card = movie_cards(db, [1])[1]
        assert card["origin_countries"] == ["DE", "PL"] and card["title_pl"] == "Polski"
        assert card["tagline_pl"] is None and card["popularity"] == 14
        assert card["vod"]["PL"]["providers"][0]["access_types"] == ["buy", "rent"]
        imported = db.get(CatalogueMovie, 1).imported_at
    payloads[1].update(popularity=0, origin_country=["FR"], translations={"translations": []})
    payloads[1]["watch/providers"]["results"] = {}
    run(dynamic=True, movie_id=1)
    assert calls == [(1, "watch/providers")]
    with sessions() as db:
        card = movie_cards(db, [1])[1]
        assert card["vod"]["PL"]["providers"] == [] and "DE" in card["vod"]
        assert card["popularity"] == 0 and card["origin_countries"] == ["DE", "PL"]
    run()
    with sessions() as db:
        card = movie_cards(db, [1])[1]
        assert card["origin_countries"] == ["FR"] and card["title_pl"] == "Polski"
        assert db.get(CatalogueMovie, 1).imported_at == imported
        assert not db.get(CatalogueMovie, 2).active


@pytest.mark.parametrize("bad", [None, {"results": {"PL": {"unknown": []}}}, {"results": None}])
def test_bad_response_preserves_offers_resume_only_failed(catalogue, bad):
    sessions, payloads, calls = catalogue
    if bad is None:
        del payloads[1]
    else:
        payloads[1]["watch/providers"] = bad
    payloads[2]["popularity"] = 100
    with pytest.raises(ImportFailure, match="Failed IDs"):
        run()
    with sessions() as db:
        cards = movie_cards(db, [1, 2])
        assert cards[1]["vod"]["PL"]["providers"] and cards[2]["popularity"] == 100
    calls.clear()
    payloads[1] = details(1)
    run(resume=True)
    assert [i for i, _ in calls] == [1]


def test_missing_only_does_not_replace_already_checked_sections(catalogue):
    sessions, payloads, _ = catalogue
    with sessions.begin() as db:
        db.get(CatalogueMovie, 1).metadata_checked_at = None
    payloads[1].update(popularity=99, origin_country=["FR"])
    payloads[1]["watch/providers"]["results"] = {}
    run(missing_only=True)
    with sessions() as db:
        card = movie_cards(db, [1])[1]
        assert card["origin_countries"] == ["FR"]
        assert card["popularity"] == 14 and card["vod"]["PL"]["providers"]


def test_dry_run_and_bulk_queries(catalogue, tmp_path):
    sessions, payloads, _ = catalogue
    payloads[1]["popularity"] = 0
    run(dry_run=True)
    assert not (tmp_path / ".cache").exists()
    statements = []
    with sessions() as db:
        event.listen(db.connection(), "before_cursor_execute", lambda *args: statements.append(args[2]))
        assert movie_cards(db, [1])[1]["popularity"] == 14
        n = len(statements)
        statements.clear()
        movie_cards(db, [1, 2])
        assert len(statements) == n == 5
