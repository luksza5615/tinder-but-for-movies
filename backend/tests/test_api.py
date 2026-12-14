import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.auth import signing_keys
from backend.main import Base, MOVIES, Profile, app, get_db
from backend.movie_search import SearchError


PROJECT_URL = "https://frame-test.supabase.co"
MEMBER_A = "cf4f7563-b9c3-4629-8c12-4993bd7a7bba"
MEMBER_B = "041da7c3-eed0-41bd-b204-a3593431a7ef"
SIGNER = ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def db_sessions():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def client(monkeypatch, db_sessions):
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


def test_render_startup_checks_mcp_even_before_first_search(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    probe = AsyncMock(side_effect=SearchError(503, "Screenward is missing"))
    monkeypatch.setattr("backend.main.verify_screenward", probe)
    with TestClient(app) as client:
        probe.assert_awaited_once_with()
        assert client.get("/api/health").json()["status"] == "ok"


def test_authentication_and_shared_profile(client):
    assert client.get("/api/state", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.post("/api/profiles").status_code in (404, 405)
    a, b = member_headers(), member_headers(MEMBER_B)
    client.post("/api/votes", headers=a, json={"movie_id": MOVIES[0]["id"], "action": "like"})
    assert len(client.get("/api/state", headers=b).json()["votes"]) == 1
    assert client.post("/api/undo", headers=b).status_code == 200
    assert client.get("/api/state", headers=a).json()["votes"] == []


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "state"), ("GET", "recommendations"), ("PUT", "preferences"), ("POST", "votes"),
    ("POST", "undo"), ("DELETE", "history/passes"), ("POST", "movies/search")])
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


def test_legacy_profile_stays_private(client, db_sessions):
    with db_sessions() as db:
        db.add(Profile(token_hash="a" * 64, preferences={"genres": ["Drama"], "min_rating": 9, "max_runtime": 90}))
        db.commit()
    assert client.get("/api/state", headers=member_headers()).json()["preferences"]["genres"] == []


def test_concurrent_members_saving_same_film_create_one_undo(client, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'shared.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    def file_db():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = file_db
    def save(member):
        response = client.post("/api/votes", headers=member_headers(member),
                               json={"movie_id": MOVIES[0]["id"], "action": "like"})
        response.raise_for_status()
    try:
        with ThreadPoolExecutor(max_workers=4) as threads:
            list(threads.map(save, [MEMBER_A, MEMBER_B] * 3))
        assert client.post("/api/undo", headers=member_headers()).status_code == 200
        assert client.post("/api/undo", headers=member_headers(MEMBER_B)).status_code == 409
    finally:
        engine.dispose()


def test_vote_persistence_exclusion_and_undo(client):
    headers = member_headers()
    movie_id = MOVIES[0]["id"]
    assert client.post("/api/votes", headers=headers, json={"movie_id": movie_id, "action": "like"}).status_code == 200
    assert all(m["id"] != movie_id for m in client.get("/api/recommendations", headers=headers).json())
    assert client.get("/api/state", headers=headers).json()["votes"][0]["action"] == "like"
    client.post("/api/votes", headers=headers, json={"movie_id": movie_id, "action": "watched"})
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["votes"][0]["action"] == "like"
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["votes"] == []
    assert client.post("/api/undo", headers=headers).status_code == 409


def test_retry_is_idempotent(client):
    headers = member_headers()
    for _ in range(2):
        client.post("/api/votes", headers=headers, json={"movie_id": MOVIES[0]["id"], "action": "like"})
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["can_undo"] is False


def test_filters_and_empty_results(client):
    headers = member_headers()
    prefs = {"genres": ["Sci-Fi"], "max_runtime": 120, "min_rating": 8}
    assert client.put("/api/preferences", headers=headers, json=prefs).status_code == 200
    movies = client.get("/api/recommendations", headers=headers).json()
    assert movies
    assert all("Sci-Fi" in m["genres"] and m["runtime"] <= 120 and m["rating"] >= 8 for m in movies)
    client.put("/api/preferences", headers=headers, json={**prefs, "max_runtime": 60})
    assert client.get("/api/recommendations", headers=headers).json() == []
    assert client.put("/api/preferences", headers=headers, json={**prefs, "genres": ["invalid"]}).status_code == 422


def test_personalized_ranking(client):
    headers = member_headers()
    # A liked romance should boost other romance films, rather than watched status doing so.
    client.post("/api/votes", headers=headers, json={"movie_id": 194, "action": "like"})
    top = client.get("/api/recommendations", headers=headers).json()[0]
    assert set(top["genres"]) & {"Romance", "Comedy"}
    assert top["reason"].startswith("More")


def test_reset_passes_preserves_watchlist_and_watched(client):
    headers = member_headers()
    for movie, action in zip(MOVIES, ["like", "pass", "watched"]):
        client.post("/api/votes", headers=headers, json={"movie_id": movie["id"], "action": action})
    assert client.delete("/api/history/passes", headers=headers).status_code == 200
    state = client.get("/api/state", headers=headers).json()
    assert {v["action"] for v in state["votes"]} == {"like", "watched"}
    assert not state["can_undo"]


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
    assert client.get("/api/state", headers=b).json()["votes"] == [{"movie": movie, "action": "like"}]
    assert client.get("/api/recommendations", headers=a).json()
    assert client.post("/api/undo", headers=a).json() == {"movie_id": movie["id"]}
    assert client.get("/api/state", headers=a).json()["votes"] == []
