import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.auth import signing_keys
from backend.db import CatalogueMovie, Event, Profile, Season, SeriesCreator, Vote, database_engine
from backend.enrichment import refresh_rows
from backend.main import app, get_db
from backend.movie_search import SearchError
from backend.tmdb import Series, Film, Market, Metadata, TranslationData
from scripts.import_catalogue import Snapshot, publish


PROJECT_URL = "https://frame-test.supabase.co"
MEMBER_A = "cf4f7563-b9c3-4629-8c12-4993bd7a7bba"
MEMBER_B = "041da7c3-eed0-41bd-b204-a3593431a7ef"
SIGNER = ec.generate_private_key(ec.SECP256R1())

GENRES = {878: "Sci-Fi", 18: "Drama", 35: "Comedy", 10749: "Romance"}
CHECKED = datetime(2026, 12, 1, tzinfo=timezone.utc)
MOVIES = [
    dict(title_pl=None, overview_pl=None, tagline_pl=None, vote_count=10, origin_countries=[],
         popularity=100-position, vod={"PL": {"checked_at": CHECKED.isoformat(), "link": None,
                                             "source": "JustWatch", "providers": []}},
         id=key, title=f"Movie {key}", year=2020, runtime=100, rating=8.5, genres=genres,
         overview="Test", director="", cast="", tagline="", poster="", backdrop="", color="#38464a")
    for position, (key, genres) in enumerate([(1, ["Sci-Fi", "Drama"]), (2, ["Drama"]), (3, ["Comedy"]),
                        (4, ["Sci-Fi"]), (5, ["Romance"]), (194, ["Romance", "Comedy"])])
]


def snapshot(movies=MOVIES):
    genre_ids = {name: key for key, name in GENRES.items()}
    films = {m["id"]: Film(
        id=m["id"], title=m["title"], release_date="2020-01-01", runtime=m["runtime"],
        metadata=Metadata(checked_at=CHECKED, popularity=100-position,
                          market=Market(), polish=TranslationData(), origins=[]),
        rating=m["rating"], popularity=100 - position, vote_count=10,
        genre_ids=[genre_ids[g] for g in m["genres"]], overview=m["overview"],
        poster_path="", backdrop_path="", director="", cast="", tagline="",
    ) for position, m in enumerate(movies)}
    return Snapshot(limit=len(films), language="en-US", genres=GENRES, films=films)


@pytest.fixture
def db_sessions(tmp_path, migrate, monkeypatch):
    # Separate connections for concurrent requests, on either database engine.
    postgres_url = os.getenv("TEST_POSTGRES_URL")
    engine = database_engine(postgres_url or f"sqlite:///{tmp_path / 'frame.db'}")
    if postgres_url:
        schema = f"frame_test_{uuid4().hex}"
        with engine.begin() as conn:
            conn.execute(CreateSchema(schema))

        @event.listens_for(engine, "begin")
        def select_test_schema(connection):
            connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
    try:
        migrate(engine)
        monkeypatch.setattr("backend.main.engine", engine)
        yield sessionmaker(engine, expire_on_commit=False)
    finally:
        if postgres_url:
            with engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
def client(monkeypatch, db_sessions):
    with db_sessions.begin() as db:
        publish(db, snapshot())
    monkeypatch.setenv("EXPO_PUBLIC_SUPABASE_URL", PROJECT_URL)
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", f"{MEMBER_A}, {MEMBER_B}")
    public_key = jwt.algorithms.ECAlgorithm.to_jwk(SIGNER.public_key(), as_dict=True)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda self: {"keys": [{**public_key, "kid": "test-key", "alg": "ES256"}]})
    signing_keys.cache_clear()
    def override_db():
        with db_sessions() as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as value:
        yield value
    app.dependency_overrides.clear()


def member_headers(subject=MEMBER_A, signer=SIGNER, **changes):
    now = int(time.time())
    claims = {"sub": subject, "iss": PROJECT_URL + "/auth/v1", "aud": "authenticated",
              "exp": now + 300, "iat": now, "role": "authenticated", "app_metadata": {"provider": "google", "providers": ["google"]},
              "amr": [{"method": "oauth", "timestamp": now}]}
    token = jwt.encode({**claims, **changes}, signer, algorithm="ES256", headers={"kid": "test-key"})
    return {"Authorization": f"Bearer {token}"}


def test_render_startup_checks_mcp_even_before_first_search(monkeypatch, db_sessions):
    monkeypatch.setattr("backend.main.SessionLocal", db_sessions)
    monkeypatch.setenv("RENDER", "true")
    probe = AsyncMock(side_effect=SearchError(503, "Screenward is missing"))
    monkeypatch.setattr("backend.main.verify_screenward", probe)
    with TestClient(app) as client:
        probe.assert_awaited_once_with()
        assert client.get("/api/health").json()["status"] == "ok"


def test_authentication_and_personal_profiles(client):
    assert client.get("/api/state", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.post("/api/profiles").status_code in (404, 405)
    a, b = member_headers(), member_headers(MEMBER_B)
    movie = MOVIES[0]
    client.post("/api/votes", headers=a, json={"movie_id": movie["id"], "action": "like"}).raise_for_status()
    state_b = client.get("/api/state", headers=b).json()
    assert state_b["votes"] == [] and not state_b["can_undo"]
    assert client.post("/api/undo", headers=b).status_code == 409
    assert movie["id"] in [m["id"] for m in client.get("/api/recommendations", headers=b).json()]

    client.post("/api/votes", headers=b, json={"movie_id": movie["id"], "action": "pass"}).raise_for_status()
    # The same Supabase subject keeps its profile across sessions and email changes.
    new_a = member_headers(session_id=str(uuid4()), email="updated@example.org")
    assert client.get("/api/state", headers=new_a).json()["votes"] == [{"movie": movie, "action": "like"}]
    client.post("/api/votes", headers=new_a, json={"movie_id": movie["id"], "action": "watched"}).raise_for_status()
    assert client.get("/api/state", headers=b).json()["votes"] == [{"movie": movie, "action": "pass"}]
    client.post("/api/undo", headers=b).raise_for_status()
    assert client.get("/api/state", headers=b).json()["votes"] == []
    assert client.get("/api/state", headers=a).json()["votes"] == [{"movie": movie, "action": "watched"}]


def test_legacy_watchlist_endpoint_only_returns_current_saves(client):
    a, b = member_headers(), member_headers(MEMBER_B)
    path = "/api/watchlist/others"
    mine, theirs, both, passed, watched = MOVIES[:5]
    for headers, movie, action in [
        (a, mine, "like"), (a, both, "like"), (b, theirs, "like"),
        (b, both, "like"), (b, passed, "pass"), (b, watched, "watched"),
    ]:
        client.post("/api/votes", headers=headers, json={"movie_id": movie["id"], "action": action}).raise_for_status()

    assert client.get(path, headers=a).json() == [both, theirs]
    assert client.get(path, headers=b).json() == [both, mine]
    client.post("/api/votes", headers=a, json={"movie_id": both["id"], "action": "watched"}).raise_for_status()
    assert client.get(path, headers=b).json() == [mine]
    assert client.get(path, headers=a).json() == [both, theirs]
    client.post("/api/undo", headers=a).raise_for_status()
    assert client.get(path, headers=b).json() == [both, mine]


def test_other_watchlists_deduplicate_and_respect_membership(client, monkeypatch):
    third = str(uuid4())
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", f"{MEMBER_A}, {MEMBER_B}, {third}")
    for member, movie in [(MEMBER_B, MOVIES[0]), (third, MOVIES[0]), (third, MOVIES[1])]:
        client.post("/api/votes", headers=member_headers(member),
                    json={"movie_id": movie["id"], "action": "like"}).raise_for_status()
    path = "/api/watchlist/others"
    headers = member_headers()
    assert client.get(path, headers=headers).json() == [MOVIES[1], MOVIES[0]]
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", f"{MEMBER_A}, {MEMBER_B}")
    assert client.get(path, headers=headers).json() == [MOVIES[0]]
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", MEMBER_A)
    assert client.get(path, headers=headers).json() == []


def test_watchlist_activity_groups_current_choices_per_action(client, monkeypatch):
    third = str(uuid4())
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", f"{MEMBER_A}, {MEMBER_B}, {third}")
    a, b, c = member_headers(), member_headers(MEMBER_B), member_headers(third)
    path = "/api/watchlist/activity"
    first, second, mine, shared = MOVIES[:4]
    for headers, movie, action in [
        (a, mine, "pass"), (a, second, "watched"), (a, shared, "like"),
        (b, first, "watched"), (b, second, "pass"), (b, shared, "like"),
        (c, first, "watched"), (c, second, "pass"), (c, shared, "watched"),
    ]:
        client.post("/api/votes", headers=headers, json={"movie_id": movie["id"], "action": action}).raise_for_status()

    assert client.get(path, headers=a).json() == {"like": [shared], "watched": [shared, first], "pass": [second]}
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", f"{MEMBER_A}, {MEMBER_B}")
    expected = {"like": [shared], "watched": [first], "pass": [second]}
    assert client.get(path, headers=a).json() == expected
    client.post("/api/votes", headers=b, json={"movie_id": first["id"], "action": "like"}).raise_for_status()
    assert client.get(path, headers=a).json() == {"like": [shared, first], "watched": [], "pass": [second]}
    client.post("/api/undo", headers=b).raise_for_status()
    assert client.get(path, headers=a).json() == expected
    client.post("/api/votes", headers=b, json={"movie_id": second["id"], "action": "like"}).raise_for_status()
    assert client.get(path, headers=a).json() == {"like": [shared, second], "watched": [first], "pass": []}
    assert client.get(path, headers=b).json() == {"like": [shared], "watched": [second], "pass": [mine]}
    monkeypatch.setenv("SUPABASE_ALLOWED_USER_IDS", MEMBER_A)
    assert client.get(path, headers=a).json() == {"like": [], "watched": [], "pass": []}


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "watchlist/activity"), ("DELETE", "watchlist/1"),
    ("GET", "state"), ("GET", "watchlist/others"), ("GET", "recommendations"), ("PUT", "preferences"), ("POST", "votes"),
    ("POST", "undo"), ("POST", "movies/search")])
def test_protected_routes_require_membership(client, method, path):
    assert client.request(method, f"/api/{path}").status_code == 401
    assert client.request(method, f"/api/{path}", headers=member_headers("other-user")).status_code == 403


@pytest.mark.parametrize("changes", [
    {"iss": "https://other.invalid/auth/v1"}, {"aud": "elsewhere"}, {"exp": 1},
    {"role": "service_role"}, {"app_metadata": {"provider": "email"}}, {"is_anonymous": True},
    {"amr": [{"method": "password"}]}, {"amr": [{"method": "oauth", "provider": "other"}]},
    {"app_metadata": {"provider": "google", "providers": ["google", "github"]}},
    {"signer": ec.generate_private_key(ec.SECP256R1())}])
def test_invalid_session_rejected(client, changes):
    assert client.get("/api/state", headers=member_headers(**changes)).status_code == 401


def test_deny_by_default_and_unavailable_verifier(client, monkeypatch):
    monkeypatch.delenv("SUPABASE_ALLOWED_USER_IDS")
    assert client.get("/api/state", headers=member_headers()).status_code == 403
    def offline(self):
        raise jwt.PyJWKClientConnectionError("offline")
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", offline)
    signing_keys.cache_clear()
    assert client.get("/api/state", headers=member_headers()).status_code == 503


@pytest.mark.parametrize("old_key", ["default", "a" * 64])
def test_legacy_profile_stays_private(client, db_sessions, old_key):
    with db_sessions() as db:
        old = Profile(token_hash=old_key, preferences={"genres": ["Drama"], "min_rating": 9, "max_runtime": 90})
        db.add(old)
        db.flush()
        db.add(Vote(profile_id=old.id, movie_id=MOVIES[0]["id"], action="pass"))
        db.add(Vote(profile_id=old.id, movie_id=MOVIES[1]["id"], action="like"))
        db.add(Event(profile_id=old.id, movie_id=MOVIES[0]["id"]))
        db.commit()
    headers = member_headers()
    state = client.get("/api/state", headers=headers).json()
    assert state["preferences"]["genres"] == []
    assert state["votes"] == [] and not state["can_undo"]
    assert client.get("/api/watchlist/others", headers=headers).json() == []
    assert client.get("/api/watchlist/activity", headers=headers).json() == {"like": [], "watched": [], "pass": []}
    assert client.post("/api/undo", headers=headers).status_code == 409
    with db_sessions() as db:
        assert db.scalars(select(Vote.profile_id)).all() == [old.id, old.id]
        assert db.scalar(select(Event.profile_id)) == old.id


def test_concurrent_votes_create_one_undo_per_member(client):
    def save(member):
        response = client.post("/api/votes", headers=member_headers(member),
                               json={"movie_id": MOVIES[0]["id"], "action": "like"})
        response.raise_for_status()
    with ThreadPoolExecutor(max_workers=4) as threads:
        list(threads.map(save, [MEMBER_A, MEMBER_B] * 3))
    for member in (MEMBER_A, MEMBER_B):
        headers = member_headers(member)
        assert client.post("/api/undo", headers=headers).status_code == 200
        assert client.post("/api/undo", headers=headers).status_code == 409


def test_remove_from_watchlist_clears_only_my_save_and_can_be_undone(client):
    a, b = member_headers(), member_headers(MEMBER_B)
    movie = MOVIES[0]
    path = f"/api/watchlist/{movie['id']}"
    for headers in (a, b):
        client.post("/api/votes", headers=headers, json={"movie_id": movie["id"], "action": "like"}).raise_for_status()

    client.delete(path, headers=a).raise_for_status()
    client.delete(path, headers=a).raise_for_status()  # A retry must not add another undo event.
    assert client.get("/api/state", headers=a).json()["votes"] == []
    assert client.get("/api/watchlist/activity", headers=b).json() == {"like": [], "watched": [], "pass": []}
    assert client.get("/api/watchlist/activity", headers=a).json()["like"] == [movie]
    assert any(m["id"] == movie["id"] for m in client.get("/api/recommendations", headers=a).json())

    client.post("/api/undo", headers=a).raise_for_status()
    assert client.get("/api/state", headers=a).json()["votes"] == [{"movie": movie, "action": "like"}]
    client.post("/api/undo", headers=a).raise_for_status()
    assert client.get("/api/state", headers=a).json()["votes"] == []
    assert client.post("/api/undo", headers=a).status_code == 409


@pytest.mark.parametrize("action", ["pass", "watched"])
def test_stale_watchlist_removal_preserves_new_choice(client, action):
    headers = member_headers()
    movie = MOVIES[0]
    for choice in ("like", action):
        client.post("/api/votes", headers=headers, json={"movie_id": movie["id"], "action": choice}).raise_for_status()
    client.delete(f"/api/watchlist/{movie['id']}", headers=headers).raise_for_status()
    assert client.get("/api/state", headers=headers).json()["votes"] == [{"movie": movie, "action": action}]
    client.post("/api/undo", headers=headers).raise_for_status()
    assert client.get("/api/state", headers=headers).json()["votes"] == [{"movie": movie, "action": "like"}]


@pytest.mark.parametrize("action", ["like", "pass"])
def test_vote_persistence_exclusion_and_undo(client, action):
    headers = member_headers()
    movie_id = MOVIES[0]["id"]
    assert client.post("/api/votes", headers=headers, json={"movie_id": movie_id, "action": action}).status_code == 200
    assert all(m["id"] != movie_id for m in client.get("/api/recommendations", headers=headers).json())
    assert client.get("/api/state", headers=headers).json()["votes"][0]["action"] == action
    client.post("/api/votes", headers=headers, json={"movie_id": movie_id, "action": "watched"})
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["votes"][0]["action"] == action
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["votes"] == []
    assert any(m["id"] == movie_id for m in client.get("/api/recommendations", headers=headers).json())
    assert client.post("/api/undo", headers=headers).status_code == 409


def test_retry_is_idempotent(client):
    headers = member_headers()
    for _ in range(2):
        client.post("/api/votes", headers=headers, json={"movie_id": MOVIES[0]["id"], "action": "like"})
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["can_undo"] is False


def test_filters_and_empty_results(client):
    headers = member_headers()
    other = member_headers(MEMBER_B)
    initial = client.get("/api/recommendations", headers=other).json()
    prefs = {"genres": ["Sci-Fi"], "max_runtime": 120, "min_rating": 8}
    assert client.put("/api/preferences", headers=headers, json=prefs).status_code == 200
    movies = client.get("/api/recommendations", headers=headers).json()
    assert movies
    assert all("Sci-Fi" in m["genres"] and m["runtime"] <= 120 and m["rating"] >= 8 for m in movies)
    client.put("/api/preferences", headers=headers, json={**prefs, "max_runtime": 60})
    assert client.get("/api/recommendations", headers=headers).json() == []
    assert client.get("/api/recommendations", headers=other).json() == initial
    assert client.put("/api/preferences", headers=headers, json={**prefs, "genres": ["invalid"]}).status_code == 422


def test_discover_overrides_do_not_change_taste(client, db_sessions):
    from backend.db import MovieVodMarket, MovieVodOffer

    data = snapshot()
    for key, language, provider_id, provider in [
        (1, "pl", 8, "Netflix"), (2, "en", 10, "Amazon Video"),
        (3, "fr", 8, "Netflix"), (4, "en", 119, "Amazon Prime Video"),
    ]:
        metadata = data.films[key].metadata
        metadata.original_language = language
        metadata.market = Market(rent=[dict(provider_id=provider_id, provider_name=provider)])
    with db_sessions.begin() as db:
        publish(db, data)
        db.add(MovieVodMarket(movie_id=4, market="US", checked_at=CHECKED))
        db.flush()
        db.add(MovieVodOffer(movie_id=4, market="US", provider_id=8, access_type="rent"))

    headers = member_headers()
    path = "/api/recommendations"
    taste = dict(media_types=["movie"], languages=["PL"], vod=["Netflix"])
    client.put("/api/preferences", headers=headers, json=taste).raise_for_status()
    initial = client.get(path, headers=headers).json()
    assert [card["id"] for card in initial] == [1]

    def search(**filters):
        response = client.post(path, headers=headers, json=filters)
        response.raise_for_status()
        return [card["id"] for card in response.json()]

    assert search(languages=["Others"]) == [3]
    assert search(languages=["EN", "Others"], vod=["Netflix", "Amazon Video"]) == [2, 3]
    assert search(languages=["PL", "EN"], vod=["Netflix"]) == [1]
    assert search(vod=["Amazon Prime Video"]) == [4]
    assert client.post(path, headers=headers, json={"languages": ["FR"]}).status_code == 422
    assert client.get(path, headers=headers).json() == initial
    saved = client.get("/api/state", headers=headers).json()["preferences"]
    assert all(saved[key] == value for key, value in taste.items())


def test_minimum_year_defaults_and_discover_override(client, db_sessions):
    with db_sessions.begin() as db:
        db.get(CatalogueMovie, 1).release_date = date(1989, 12, 31)
        db.get(CatalogueMovie, 2).release_date = date(1990, 1, 1)
        db.get(CatalogueMovie, 3).release_date = None

    headers = member_headers()
    path = "/api/recommendations"
    assert client.get("/api/state", headers=headers).json()["preferences"]["min_year"] == 1990
    assert [m["id"] for m in client.get(path, headers=headers).json()] == [2, 4, 5, 194]
    client.put("/api/preferences", headers=headers, json={"min_year": 2020}).raise_for_status()
    temporary = client.post(path, headers=headers, json={"min_year": 1989}).json()
    assert [m["id"] for m in temporary] == [1, 2, 4, 5, 194]
    assert [m["id"] for m in client.get(path, headers=headers).json()] == [4, 5, 194]
    assert client.put("/api/preferences", headers=headers, json={"min_year": 199}).status_code == 422
    client.put("/api/preferences", headers=headers, json={"min_year": None}).raise_for_status()
    assert len(client.get(path, headers=headers).json()) == len(MOVIES)


def test_year_then_rating_break_popularity_ties_before_limit(client, db_sessions):
    with db_sessions.begin() as db:
        for key, released, rating in [(1, date(2024, 1, 1), 10), (2, date(2025, 12, 1), 7),
                                      (3, date(2025, 1, 1), 8), (4, None, 10)]:
            movie = db.get(CatalogueMovie, key)
            movie.popularity, movie.release_date, movie.rating = 100, released, rating
    deck = client.get("/api/recommendations?limit=3", headers=member_headers()).json()
    assert [card["id"] for card in deck] == [3, 2, 1]


def test_personalized_reasons_preserve_popularity_order(client):
    headers = member_headers()
    client.post("/api/votes", headers=headers, json={"movie_id": 194, "action": "like"})
    deck = client.get("/api/recommendations", headers=headers).json()
    assert [card["id"] for card in deck] == [1, 2, 3, 4, 5]
    assert deck[-1]["reason"].startswith("More")


def test_invalid_votes(client):
    headers = member_headers()
    assert client.post("/api/votes", headers=headers, json={"movie_id": -1, "action": "like"}).status_code == 404
    assert client.post("/api/votes", headers=headers, json={"movie_id": MOVIES[0]["id"], "action": "unknown"}).status_code == 422


def test_search_auth_validation_and_missing_configuration(client, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("TMDB_API_KEY", "fixture")
    path = "/api/movies/search"
    assert client.post(path, json={"query": "polskie filmy"}).status_code == 401
    headers = member_headers()
    for value in ["  ", "x" * 501]:
        assert client.post(path, headers=headers, json={"query": value}).status_code == 422
    response = client.post(path, headers=headers, json={"query": "polskie filmy"})
    assert response.status_code == 503
    assert "OPENROUTER_API_KEY" in response.json()["detail"]
    assert client.get("/api/recommendations", headers=headers).json()


def test_search_results_support_persistent_votes_and_undo(client, monkeypatch):
    movie = {**MOVIES[0], "id": 900001, "title": "Search fixture", "source": "screenward"}
    async def search(query):
        assert query == "polskie filmy"
        return {"movies": [movie], "filters": ["Original language · PL"]}
    monkeypatch.setattr("backend.main.search_movies", search)
    a, b = member_headers(), member_headers(MEMBER_B)
    for _ in range(2):
        result = client.post("/api/movies/search", headers=a, json={"query": " polskie filmy "})
        assert result.status_code == 200 and result.json()["movies"] == [movie]
    client.post("/api/votes", headers=a, json={"movie_id": movie["id"], "action": "like"}).raise_for_status()
    assert client.get("/api/state", headers=a).json()["votes"] == [{"movie": movie, "action": "like"}]
    assert client.get("/api/state", headers=b).json()["votes"] == []
    assert client.get("/api/watchlist/others", headers=b).json() == [movie]
    client.post("/api/votes", headers=b, json={"movie_id": movie["id"], "action": "watched"}).raise_for_status()
    assert client.get("/api/watchlist/activity", headers=a).json() == {"like": [], "watched": [movie], "pass": []}
    assert client.get("/api/recommendations", headers=a).json()
    assert client.post("/api/undo", headers=a).json() == {"movie_id": movie["id"]}
    assert client.get("/api/watchlist/others", headers=b).json() == []
    assert client.get("/api/state", headers=a).json()["votes"] == []
    assert client.get("/api/state", headers=b).json()["votes"] == [{"movie": movie, "action": "watched"}]


def test_catalogue_merge_is_atomic_and_history_stays_readable(client, db_sessions):
    headers = member_headers()
    client.post("/api/votes", headers=headers, json={"movie_id": 1, "action": "like"}).raise_for_status()
    replacement = snapshot([{**MOVIES[1], "title": "New title", "genres": ["Sci-Fi"]},
                            {**MOVIES[2], "id": 200}])
    replacement.genres[878] = "Science Fiction"
    with pytest.raises(RuntimeError):
        with db_sessions.begin() as db:
            publish(db, replacement)
            raise RuntimeError("Rollback")
    assert client.get("/api/health").json()["catalogue_size"] == len(MOVIES)
    with db_sessions.begin() as db:
        assert publish(db, replacement) == {"inserted": 1, "refreshed": 1}
    with db_sessions.begin() as db:
        assert publish(db, replacement) == {"inserted": 0, "refreshed": 2}
    assert client.get("/api/health").json()["catalogue_size"] == len(MOVIES) + 1
    state = client.get("/api/state", headers=headers).json()
    assert state["catalogue_size"] == len(MOVIES) + 1 and "Sci-Fi" in state["genres"]
    assert state["votes"] == [{"movie": MOVIES[0], "action": "like"}]
    movies = client.get("/api/recommendations", headers=headers).json()
    assert {m["id"] for m in movies} == {2, 3, 4, 5, 194, 200}
    updated = next(m for m in movies if m["id"] == 2)
    assert updated["title"] == "New title" and updated["genres"] == ["Sci-Fi"]
    assert client.post("/api/undo", headers=headers).json() == {"movie_id": 1}
    assert len(client.get("/api/recommendations", headers=headers).json()) == len(MOVIES) + 1


def test_series_refresh_replaces_seasons_and_creators(db_sessions):
    data = snapshot([MOVIES[0]])
    data.media_type = "tv"
    metadata = data.films[1].metadata
    metadata.series = Series(
        number_of_seasons=1, number_of_episodes=5, type="Scripted", status="Ended",
        creators=["A", "B"], seasons=[
            dict(id=45, season_number=1, name="Season 1", episode_count=5),
            dict(id=46, season_number=0, name="Specials", episode_count=1),
        ])
    assert "series" not in CatalogueMovie.__table__.columns
    with db_sessions.begin() as db:
        publish(db, data)
        assert db.get(Season, (-1, 0)).id == 46
        assert db.get(SeriesCreator, (-1, 1)).name == "B"
    with db_sessions.begin() as db:
        refresh_rows(db, {-1: metadata.model_copy(update={"series": None})})
        assert db.get(Season, (-1, 0)).id == 46
    metadata.series.seasons.pop()
    metadata.series.creators = ["C"]
    with db_sessions.begin() as db:
        refresh_rows(db, {-1: metadata})
    with db_sessions() as db:
        assert db.get(Season, (-1, 0)) is None
        assert db.get(Season, (-1, 1)).id == 45
        assert db.get(SeriesCreator, (-1, 1)) is None
        assert db.get(SeriesCreator, (-1, 0)).name == "C"


def test_tv_and_movie_share_tmdb_id_but_have_independent_votes(client, db_sessions):
    data = snapshot([{**MOVIES[0], "title": "Show", "runtime": None}])
    data.media_type = "tv"
    series = Series(number_of_seasons=1, number_of_episodes=8, last_air_date="2025-01-02",
                    type="Scripted", status="Returning Series", seasons=[
                        dict(id=45, season_number=1, name="Season 1", episode_count=8, air_date=None)])
    data.films[1].metadata.series = series
    with db_sessions.begin() as db:
        assert publish(db, data)["inserted"] == 1
        series.status = "Ended"
        assert publish(db, data)["refreshed"] == 1
    headers = member_headers()
    path = "/api/recommendations"
    cards = {c["id"]: c for c in client.get(path, headers=headers).json()}
    for types, expected in [(["tv"], {-1}), (["movie"], set(cards) - {-1}), (["tv", "movie"], set(cards))]:
        filtered = client.post(path, headers=headers, json={"media_types": types}).json()
        assert {card["id"] for card in filtered} == expected
    assert cards[1]["title"] == "Movie 1"
    assert cards[-1]["tmdb_id"] == 1 and cards[-1]["media_type"] == "tv"
    assert cards[-1]["series"] == series.model_dump(mode="json")
    assert cards[-1]["genres"] == cards[1]["genres"]
    client.post("/api/votes", headers=headers, json={"movie_id": -1, "action": "like"}).raise_for_status()
    assert client.get("/api/state", headers=headers).json()["votes"][0]["movie"]["series"]["status"] == "Ended"
    assert 1 in [c["id"] for c in client.get(path, headers=headers).json()]
    assert client.post("/api/undo", headers=headers).json()["movie_id"] == -1
    assert client.get(path, headers=headers, params={"prefer_id": -1, "limit": 1}).json()[0]["id"] == -1


def test_rank_then_limit_and_undo_respects_filters(client, db_sessions):
    films = [{**MOVIES[0], "id": i} for i in range(1, 65)] + [MOVIES[-1], MOVIES[4] | {"id": 65}]
    with db_sessions.begin() as db:
        publish(db, snapshot(films))
    headers = member_headers()
    path = "/api/recommendations"
    assert len(client.get(path, headers=headers).json()) == 20
    for limit in [0, 51]:
        assert client.get(path, headers=headers, params={"limit": limit}).status_code == 422
    client.post("/api/votes", headers=headers, json={"movie_id": 194, "action": "like"}).raise_for_status()
    first = client.get(path, headers=headers, params={"limit": 1, "prefer_id": 194}).json()
    assert first[0]["id"] == 1
    undone = client.post("/api/undo", headers=headers).json()["movie_id"]
    params = {"limit": 1, "prefer_id": undone}
    assert client.get(path, headers=headers, params=params).json()[0]["id"] == 194
    client.put("/api/preferences", headers=headers, json={"genres": ["Sci-Fi"]}).raise_for_status()
    assert client.get(path, headers=headers, params=params).json()[0]["id"] == 1


def test_search_cannot_overwrite_catalogue_or_duplicate_genre_weight(client, monkeypatch):
    partial = {**MOVIES[0], "title": "From search", "genres": ["Comedy"], "source": "screenward"}
    monkeypatch.setattr("backend.main.search_movies", AsyncMock(return_value={"movies": [partial], "filters": []}))
    headers = member_headers()
    client.post("/api/movies/search", headers=headers, json={"query": "film"}).raise_for_status()
    client.post("/api/votes", headers=headers, json={"movie_id": 1, "action": "like"}).raise_for_status()
    card = client.get("/api/state", headers=headers).json()["votes"][0]["movie"]
    assert card == MOVIES[0]
    assert card["popularity"] == 100 and card["vod"]["PL"]["providers"] == []
    deck = client.get("/api/recommendations", headers=headers).json()
    assert deck[0]["id"] == 2
    assert not next(m for m in deck if m["id"] == 3)["reason"].startswith("More")


def test_no_catalogue_or_orphaned_votes(client, db_sessions):
    from backend.db import CatalogueMovie, Genre, MovieGenre
    headers = member_headers()
    client.post("/api/votes", headers=headers, json={"movie_id": 1, "action": "like"}).raise_for_status()
    with db_sessions.begin() as db:
        for model in (MovieGenre, CatalogueMovie, Genre):
            db.execute(model.__table__.delete())
    assert client.get("/api/health").json() == {"status": "ok", "catalogue_size": 0}
    state = client.get("/api/state", headers=headers).json()
    assert state["votes"] == state["genres"] == [] and state["can_undo"] is False
    assert client.get("/api/recommendations", headers=headers).json() == []
    assert client.post("/api/undo", headers=headers).status_code == 409
    assert client.get("/api/watchlist/others", headers=member_headers(MEMBER_B)).json() == []
