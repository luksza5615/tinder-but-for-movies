"""Frame's movie API. Each approved Supabase account has its own profile."""
from collections.abc import Collection
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint, create_engine, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from backend.auth import allowed_user_ids, require_member
from backend.movie_search import SearchError, search_movies, verify_screenward

ROOT = Path(__file__).resolve().parent.parent
MOVIES = json.loads((Path(__file__).parent / "catalogue.json").read_text(encoding="utf-8"))
MOVIE_MAP = {m["id"]: m for m in MOVIES}
GENRES = sorted({g for m in MOVIES for g in m["genres"]})


def database_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    return create_engine(url, pool_pre_ping=True)


engine = database_engine(os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'frame.db'}"))
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class DiscoveredMovie(Base):
    __tablename__ = "discovered_movies"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    card: Mapped[dict] = mapped_column(JSON)


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    preferences: Mapped[dict] = mapped_column(JSON, default=lambda: {"genres": [], "min_rating": 0, "max_runtime": 240})


class Vote(Base):
    __tablename__ = "votes"
    __table_args__ = (UniqueConstraint("profile_id", "movie_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("profiles.id"), index=True)
    movie_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(12))


class Event(Base):
    __tablename__ = "vote_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("profiles.id"), index=True)
    movie_id: Mapped[int] = mapped_column(Integer)
    previous_action: Mapped[str | None] = mapped_column(String(12), nullable=True)


Base.metadata.create_all(engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("RENDER") == "true":
        try:
            await verify_screenward()
        except SearchError:
            # The probe logs the cause. The curated catalogue can still serve requests.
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
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    return insert(Profile).values(token_hash=key)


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


class Preferences(BaseModel):
    genres: list[str] = Field(default_factory=list, max_length=20)
    min_rating: float = Field(default=0, ge=0, le=10)
    max_runtime: int = Field(default=240, ge=60, le=240)


class VoteInput(BaseModel):
    movie_id: int
    action: Literal["like", "pass", "watched"]


class MovieQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=500)


def movie_cards(db: Session, ids: Collection[int]) -> dict[int, dict]:
    cards = {i: MOVIE_MAP[i] for i in ids if i in MOVIE_MAP}
    if ids:
        rows = db.execute(select(DiscoveredMovie.id, DiscoveredMovie.card).where(DiscoveredMovie.id.in_(ids)))
        cards.update((movie_id, card) for movie_id, card in rows)
    return cards


@app.get("/api/health")
def health():
    return {"status": "ok", "catalogue_size": len(MOVIES)}


@app.get("/api/state")
def state(profile: Profile = Depends(get_profile), db: Session = Depends(get_db)):
    votes = db.scalars(select(Vote).where(Vote.profile_id == profile.id).order_by(Vote.id.desc())).all()
    cards = movie_cards(db, {v.movie_id for v in votes})
    return {"preferences": profile.preferences, "genres": GENRES, "catalogue_size": len(MOVIES),
            "votes": [{"movie": cards[v.movie_id], "action": v.action} for v in votes],
            "can_undo": db.scalar(select(Event.id).where(Event.profile_id == profile.id).limit(1)) is not None}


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
    if any(g not in GENRES for g in value.genres):
        raise HTTPException(422, "Unknown genre.")
    profile.preferences = value.model_dump()
    db.commit()
    return profile.preferences


@app.get("/api/recommendations")
def recommendations(profile: Profile = Depends(get_profile), db: Session = Depends(get_db)):
    votes = db.scalars(select(Vote).where(Vote.profile_id == profile.id)).all()
    seen = {v.movie_id for v in votes}
    cards = movie_cards(db, seen)
    affinity: dict[str, float] = {}
    for vote in votes:
        for genre in cards[vote.movie_id]["genres"]:
            if genre == "Science Fiction":
                genre = "Sci-Fi"
            affinity[genre] = affinity.get(genre, 0) + {"like": 1, "pass": -0.3, "watched": 0}[vote.action]
    prefs = profile.preferences
    candidates = [m for m in MOVIES if m["id"] not in seen and m["rating"] >= prefs["min_rating"] and m["runtime"] <= prefs["max_runtime"] and (not prefs["genres"] or set(m["genres"]) & set(prefs["genres"]))]
    def score(movie):
        # Keep the editorial order for cold start, adapt ordering once taste signals exist.
        return sum(affinity.get(g, 0) for g in movie["genres"]) * 0.8 + movie["rating"] * 0.05
    if affinity:
        candidates.sort(key=score, reverse=True)
    result = []
    for m in candidates:
        favourite = next((g for g in m["genres"] if affinity.get(g, 0) > 0), None)
        selected = next((g for g in m["genres"] if g in prefs["genres"]), None)
        reason = f"More {favourite.lower()} to fall for" if favourite else f"For your love of {selected.lower()}" if selected else "A little movie magic, picked for you"
        result.append({**m, "reason": reason})
    return result


@app.post("/api/movies/search")
async def movie_search(value: MovieQuery, _member: str = Depends(require_member), db: Session = Depends(get_db)):
    try:
        result = await search_movies(value.query)
    except SearchError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    if result["movies"]:
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
        rows = [{"id": film["id"], "card": film} for film in sorted(result["movies"], key=lambda m: m["id"])]
        statement = insert(DiscoveredMovie).values(rows)
        db.execute(statement.on_conflict_do_update(index_elements=["id"], set_={"card": statement.excluded.card}))
        db.commit()
    return result


@app.post("/api/votes")
def vote(value: VoteInput, profile: Profile = Depends(lock_profile), db: Session = Depends(get_db)):
    if value.movie_id not in MOVIE_MAP and db.get(DiscoveredMovie, value.movie_id) is None:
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
    event = db.scalar(select(Event).where(Event.profile_id == profile.id).order_by(Event.id.desc()).limit(1))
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
