"""Frame's movie API. Each approved Supabase account has its own profile."""
from contextlib import asynccontextmanager
import os
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.auth import allowed_user_ids, require_member
from backend.catalogue import Preferences, catalogue_size, genre_names, movie_cards, recommend
from backend.db import (ROOT, CatalogueMovie, DiscoveredMovie, Event, Profile,
                        SessionLocal, Vote, engine, insert_for)
from backend.movie_search import SearchError, search_movies, verify_screenward
from backend.schema import require_current_schema


@asynccontextmanager
async def lifespan(app: FastAPI):
    require_current_schema(engine)
    if os.getenv("RENDER") == "true":
        try:
            await verify_screenward()
        except SearchError:
            # The probe logs the cause. The database catalogue can still serve requests.
            pass
    yield


app = FastAPI(title="Frame API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8081,http://localhost:8000,http://127.0.0.1:8000").split(","), allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"])


def get_db():
    with SessionLocal() as db:
        yield db


def profile_key(member: str = Depends(require_member)) -> str:
    # Reuse the unique column without matching "default" or legacy device SHA-256 hashes.
    return f"supabase:{member}"


def profile_insert(db: Session, key: str):
    return insert_for(db, Profile).values(token_hash=key)


def get_profile(key: str = Depends(profile_key), db: Session = Depends(get_db)):
    query = select(Profile).where(Profile.token_hash == key)
    profile = db.scalar(query)
    if profile is None:
        db.execute(profile_insert(db, key).on_conflict_do_nothing(index_elements=["token_hash"]))
        db.commit()
        profile = db.scalars(query).one()
    return profile


def lock_profile(key: str = Depends(profile_key), db: Session = Depends(get_db)):
    # Lock this account through the entire mutation, including its undo event.
    # PostgreSQL can lock an existing row without rewriting it on every vote.
    if db.get_bind().dialect.name == "postgresql":
        profile = db.scalar(select(Profile).where(Profile.token_hash == key).with_for_update())
        if profile is not None:
            return profile
    # Serialize SQLite writers and handle concurrent first writes on both databases.
    statement = profile_insert(db, key).on_conflict_do_update(
        index_elements=["token_hash"], set_={"token_hash": key})
    return db.scalars(statement.returning(Profile)).one()


class VoteInput(BaseModel):
    movie_id: int
    action: Literal["like", "pass", "watched"]


class MovieQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=500)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {"status": "ok", "catalogue_size": catalogue_size(db)}


def latest_event(profile_id: int):
    # Old votes without any stored card are invisible and must not consume Undo.
    catalogue = select(CatalogueMovie.id).where(CatalogueMovie.id == Event.movie_id)
    searched = select(DiscoveredMovie.id).where(DiscoveredMovie.id == Event.movie_id)
    return (select(Event).where(Event.profile_id == profile_id, catalogue.exists() | searched.exists())
            .order_by(Event.id.desc()).limit(1))


@app.get("/api/state")
def state(profile: Profile = Depends(get_profile), db: Session = Depends(get_db)):
    votes = db.scalars(select(Vote).where(Vote.profile_id == profile.id).order_by(Vote.id.desc())).all()
    cards = movie_cards(db, {v.movie_id for v in votes})
    return {"preferences": Preferences.model_validate(profile.preferences), "genres": genre_names(db), "catalogue_size": catalogue_size(db),
            "votes": [{"movie": cards[v.movie_id], "action": v.action} for v in votes if v.movie_id in cards],
            "can_undo": db.scalar(latest_event(profile.id)) is not None}


def other_member_films(member: str, db: Session, actions: tuple[str, ...]) -> dict[str, list[dict]]:
    # Group current choices by action without returning member identities or vote counts.
    result: dict[str, list[dict]] = {action: [] for action in actions}
    keys = [profile_key(other) for other in allowed_user_ids() if other != member]
    if not keys:
        return result
    rows = db.execute(
        select(Vote.action, Vote.movie_id).join(Profile)
        .where(Profile.token_hash.in_(keys), Vote.action.in_(actions))
        .group_by(Vote.action, Vote.movie_id).order_by(func.max(Vote.id).desc())
    ).all()
    cards = movie_cards(db, {movie_id for _, movie_id in rows})
    for action, movie_id in rows:
        if movie_id in cards:
            result[action].append(cards[movie_id])
    return result


@app.get("/api/watchlist/others")
def other_watchlists(member: str = Depends(require_member), db: Session = Depends(get_db)):
    return other_member_films(member, db, ("like",))["like"]


@app.get("/api/watchlist/activity")
def other_activity(member: str = Depends(require_member), db: Session = Depends(get_db)):
    return other_member_films(member, db, ("like", "watched", "pass"))


@app.put("/api/preferences")
def preferences(value: Preferences, profile: Profile = Depends(lock_profile), db: Session = Depends(get_db)):
    if set(value.genres).difference(genre_names(db)):
        raise HTTPException(422, "Unknown genre.")
    profile.preferences = value.model_dump()
    db.commit()
    return profile.preferences


@app.get("/api/recommendations")
def recommendations(limit: int = Query(20, ge=1, le=50), prefer_id: int | None = Query(None, ge=-2147483647, le=2147483647),
                    profile: Profile = Depends(get_profile), db: Session = Depends(get_db)):
    return recommend(db, profile, limit, prefer_id, Preferences.model_validate(profile.preferences))


@app.post("/api/recommendations")
def filtered_recommendations(value: Preferences, limit: int = Query(20, ge=1, le=50),
                             prefer_id: int | None = Query(None, ge=-2147483647, le=2147483647),
                             profile: Profile = Depends(get_profile), db: Session = Depends(get_db)):
    if set(value.genres).difference(genre_names(db)):
        raise HTTPException(422, "Unknown genre.")
    return recommend(db, profile, limit, prefer_id, value)


@app.post("/api/movies/search")
async def movie_search(value: MovieQuery, _member: str = Depends(require_member), db: Session = Depends(get_db)):
    try:
        result = await search_movies(value.query)
    except SearchError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    if result["movies"]:
        rows = [{"id": film["id"], "card": film} for film in sorted(result["movies"], key=lambda m: m["id"])]
        statement = insert_for(db, DiscoveredMovie).values(rows)
        db.execute(statement.on_conflict_do_update(index_elements=["id"], set_={"card": statement.excluded.card}))
        db.commit()
    return result


@app.post("/api/votes")
def vote(value: VoteInput, profile: Profile = Depends(lock_profile), db: Session = Depends(get_db)):
    if db.get(CatalogueMovie, value.movie_id) is None and db.get(DiscoveredMovie, value.movie_id) is None:
        raise HTTPException(404, "Movie not found.")
    current = db.scalar(select(Vote).where(Vote.profile_id == profile.id, Vote.movie_id == value.movie_id))
    if current and current.action == value.action:
        return {"ok": True}  # A retried request must not create another undo event.
    db.add(Event(profile_id=profile.id, movie_id=value.movie_id, previous_action=current.action if current else None))
    if current:
        current.action = value.action
    else:
        db.add(Vote(profile_id=profile.id, movie_id=value.movie_id, action=value.action))
    db.commit()
    return {"ok": True}


@app.delete("/api/watchlist/{movie_id}")
def remove_from_watchlist(movie_id: int, profile: Profile = Depends(lock_profile), db: Session = Depends(get_db)):
    saved = db.scalar(select(Vote).where(
        Vote.profile_id == profile.id, Vote.movie_id == movie_id, Vote.action == "like"))
    if saved:
        db.add(Event(profile_id=profile.id, movie_id=movie_id, previous_action=saved.action))
        db.delete(saved)
        db.commit()
    return {"ok": True}


@app.post("/api/undo")
def undo(profile: Profile = Depends(lock_profile), db: Session = Depends(get_db)):
    event = db.scalar(latest_event(profile.id))
    if event is None:
        raise HTTPException(409, "Nothing to undo yet.")
    current = db.scalar(select(Vote).where(Vote.profile_id == profile.id, Vote.movie_id == event.movie_id))
    if event.previous_action:
        if current:
            current.action = event.previous_action
        else:
            db.add(Vote(profile_id=profile.id, movie_id=event.movie_id, action=event.previous_action))
    elif current:
        db.delete(current)
    db.delete(event)
    db.commit()
    return {"movie_id": event.movie_id}


# Exported Expo web app and API share one origin for a convenient local launch.
if (ROOT / "dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="web")
