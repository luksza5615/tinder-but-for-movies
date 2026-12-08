import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import Base, MOVIES, app, get_db


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def override_db():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as value:
        yield value
    app.dependency_overrides.clear()
    engine.dispose()


def profile(client):
    response = client.post("/api/profiles")
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_authentication_and_profile_isolation(client):
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state", headers={"Authorization": "Bearer invalid"}).status_code == 401
    a, b = profile(client), profile(client)
    client.post("/api/votes", headers=a, json={"movie_id": MOVIES[0]["id"], "action": "like"})
    assert len(client.get("/api/state", headers=a).json()["votes"]) == 1
    assert client.get("/api/state", headers=b).json()["votes"] == []


def test_vote_persistence_exclusion_and_undo(client):
    headers = profile(client)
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
    headers = profile(client)
    for _ in range(2):
        client.post("/api/votes", headers=headers, json={"movie_id": MOVIES[0]["id"], "action": "like"})
    client.post("/api/undo", headers=headers)
    assert client.get("/api/state", headers=headers).json()["can_undo"] is False


def test_filters_and_empty_results(client):
    headers = profile(client)
    prefs = {"genres": ["Sci-Fi"], "max_runtime": 120, "min_rating": 8}
    assert client.put("/api/preferences", headers=headers, json=prefs).status_code == 200
    movies = client.get("/api/recommendations", headers=headers).json()
    assert movies
    assert all("Sci-Fi" in m["genres"] and m["runtime"] <= 120 and m["rating"] >= 8 for m in movies)
    client.put("/api/preferences", headers=headers, json={**prefs, "max_runtime": 60})
    assert client.get("/api/recommendations", headers=headers).json() == []
    assert client.put("/api/preferences", headers=headers, json={**prefs, "genres": ["invalid"]}).status_code == 422


def test_personalized_ranking(client):
    headers = profile(client)
    # A liked romance should boost other romance films, rather than watched status doing so.
    client.post("/api/votes", headers=headers, json={"movie_id": 194, "action": "like"})
    top = client.get("/api/recommendations", headers=headers).json()[0]
    assert set(top["genres"]) & {"Romance", "Comedy"}
    assert top["reason"].startswith("More")


def test_reset_passes_preserves_watchlist_and_watched(client):
    headers = profile(client)
    for movie, action in zip(MOVIES, ["like", "pass", "watched"]):
        client.post("/api/votes", headers=headers, json={"movie_id": movie["id"], "action": action})
    assert client.delete("/api/history/passes", headers=headers).status_code == 200
    state = client.get("/api/state", headers=headers).json()
    assert {v["action"] for v in state["votes"]} == {"like", "watched"}
    assert not state["can_undo"]


def test_invalid_votes(client):
    headers = profile(client)
    assert client.post("/api/votes", headers=headers, json={"movie_id": -1, "action": "like"}).status_code == 404
    assert client.post("/api/votes", headers=headers, json={"movie_id": MOVIES[0]["id"], "action": "unknown"}).status_code == 422
