# Frame

A usable solo movie-discovery app built with **TypeScript, React Native / Expo, and Python / FastAPI**. The same frontend targets Android, iOS, and web.

## First version

- Drag a movie card left to pass or right to save it. Buttons work on every platform; web also supports arrow keys and Z to undo.
- Persistent watchlist, watched list, title search, and reversible voting.
- Genre, runtime, and rating filters with empty-state recovery.
- Recommendations learn genre affinity from likes and passes. Watched does not imply liked.
- Movie detail sheets with synopsis, director, cast, and watchlist actions.
- Responsive desktop layout and mobile bottom navigation.
- Anonymous device profiles: a random bearer token identifies each profile; only its hash is stored in the database.
- A curated 24-film demo catalogue works without API keys. Movie artwork loads from TMDB, with a local visual fallback if unavailable.

## Run locally

Requirements: Python 3.11+, uv, Node.js 20.19+ (22 LTS recommended), and pnpm.

```sh
uv sync --dev
pnpm install
pnpm build:web
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000**. FastAPI serves both the exported frontend and API. API documentation is at `/docs`. Keep the terminal running while using the app.

On Windows, `scripts/start.ps1` starts the built app. `scripts/start.ps1 -Build` also builds it. It detects the bundled Codex Node/pnpm runtime when those tools are not on PATH.

For frontend development, run the API in one terminal and `pnpm web` in another. Expo web uses port 8081 and connects to the API on port 8000 by default.

## Android and iOS

The native source is included; app-store binaries are not included. Use an **Expo SDK 55-compatible Expo Go** or a development build.

1. Set `EXPO_PUBLIC_API_URL=http://YOUR_COMPUTER_LAN_IP:8000` in `.env` (see `.env.example`). Do not use localhost on a physical phone.
2. Run `uv run uvicorn backend.main:app --host 0.0.0.0 --port 8000`.
3. Run `pnpm start`, then open the project on a device on the same network. Allow local network access through the firewall if requested.
4. `pnpm android` can open an installed Android emulator. iOS Simulator requires macOS; iOS cloud builds can be made with Expo EAS and an Apple developer account.

Native JavaScript bundles can be checked on Windows using `pnpm build:native`. This is not a substitute for device testing.

## Persistence and configuration

The backend defaults to `frame.db` (SQLite), which survives server restarts and is ignored by Git. `DATABASE_URL` can point to PostgreSQL using `postgresql+psycopg://...`. Set backend variables in the shell or start uvicorn with `--env-file .env`.

`CORS_ORIGINS` is a comma-separated allowlist; defaults allow the local Expo web app. `EXPO_PUBLIC_API_URL` is compiled into the frontend, so rebuild after changing it. With this variable unset, an exported web app uses its own origin.

Your browser/device stores its anonymous token. Clearing app storage loses access to that profile; there is no account recovery or cross-device sync in this version. The local database retains its records. Do not clear browser storage to reset recommendations: use **Your taste → Revisit passed films** instead.

## Verify

```sh
uv run pytest -q
pnpm typecheck
pnpm build:web
```

Backend tests cover profile isolation, authentication, persistence, duplicate-request handling, undo, filtering, personalized ranking, invalid input, and pass reset preserving saved/watched movies.

## Project layout

- `App.tsx`: universal UI, navigation, gesture deck, detail sheets, watchlist, and filters.
- `src/api.ts`: typed API client and device identity.
- `backend/main.py`: FastAPI endpoints, SQLAlchemy persistence, and recommendation ranking.
- `backend/catalogue.json`: curated demo films; ratings are static sample values, not a live feed.
- `backend/tests/`: API integration tests with an isolated database.

## Scope and next steps

This is a local solo MVP. Shared matching is visibly marked as coming later. Before a public release, add managed account authentication, recovery, rate limits, migrations (schema creation currently uses SQLAlchemy `create_all`), operational monitoring, and production hosting. Add session and membership tables for shared matching, keeping session votes distinct from long-term preferences.

The catalogue is deliberately finite. Live TMDB ingestion, streaming availability, trailers, and machine-learning models are not implemented. Review TMDB attribution/licensing and replace the demo catalogue with an authorized data integration before commercial distribution. This product is not endorsed or certified by TMDB.

The UI uses React Native's built-in Animated/PanResponder and local React state in this first version. Dedicated animation/server-state libraries and URL routing can be introduced as the app grows. PostgreSQL is supported but only SQLite is exercised by the included tests.
