# Frame

A usable solo movie-discovery app built with **TypeScript, React Native / Expo, and Python / FastAPI**. The same frontend targets Android, iOS, and web.

## First version

- Drag a movie card left to pass or right to save it. Buttons work on every platform; web also supports arrow keys and Z to undo.
- Persistent watchlist, watched list, title search, and reversible voting.
- Genre, runtime, and rating filters with empty-state recovery.
- Natural-language movie search in Discover, with swipeable Screenward results and persistent watchlist actions.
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

## Natural-language movie search

In **Discover**, type a request such as **„Zwróć mi polskie filmy z 2025 roku, z oceną powyżej 7/10”** and select **Search films**. The language model interprets the request. FastAPI calls Screenward over MCP and reads each movie resource for the card, poster and credits. You can swipe, save, mark as watched and undo just as in the curated deck. **Back to picks** returns to the curated recommendations.

Screenward's discovery tool supports original language, year, genre, minimum rating and sorting. Frame treats “polskie filmy” as original language `pl` and displays that choice with the results. An explicit production-country restriction is unsupported. “Powyżej 7” excludes exactly 7.0. The deck contains up to ten matches from Screenward's shortlist, and hides titles already rated by the current profile.

1. Install Git, Bash (Git Bash on Windows), and Node.js 22.12+ with npm. From the project root, build and verify Screenward. The verification uses a placeholder TMDB key and lists tools offline.

   ```sh
   bash scripts/install-screenward.sh
   uv run --locked python -m scripts.check_screenward
   ```

   The installer fetches the pinned commit, compiles TypeScript, and installs the locked production dependencies alongside `vendor/screenward/dist/index.js`. Git ignores this generated directory. Existing installations in `.cache/screenward` and `.cache/screenward-source` still work when the managed directory is absent. To use another build, set `SCREENWARD_ENTRYPOINT` to its entrypoint, either absolute or relative to the repository root. On Windows the backend can use the bundled Codex Node executable when Node is missing from PATH. [Pinned Screenward source](https://github.com/Laksh-star/screenward/tree/ab6aaa05670b4edd8b4cfb9b6fc82470978d7323)

2. Set `OPENROUTER_API_KEY` and the TMDB v3 `TMDB_API_KEY` in the backend environment or project `.env`. By default, `openrouter/free` selects an available free model that supports the search tool. To select a specific free model, set `OPENROUTER_MODEL` to its tool-capable `:free` model ID. Keep both keys server-side. [OpenRouter free models router](https://openrouter.ai/openrouter/free)

3. Run `uv sync` and start the backend with `uv run uvicorn backend.main:app --env-file .env` when using a file. On Windows, `scripts/start.ps1 -Build` builds the frontend and loads the project `.env` automatically. The server starts Screenward on demand.

## Deploy the FastAPI backend to Render

The Free web service builds Screenward with the backend on every deploy. Each interpreted search starts a Node subprocess over stdio. Only FastAPI listens on a port.

For a Blueprint-managed service, sync the updated `render.yaml`. For a manually created **Python 3 Web Service**, set the command in **Settings → Build & Deploy** and deploy the commit containing the script. Leave **Root Directory** blank to use the repository root. [Render build commands](https://render.com/docs/deploys#build-command)

- **Build Command** — `bash scripts/render-build.sh`
- **Start Command** — `uv run --no-sync uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path** — `/api/health`
- **Runtime versions** — `PYTHON_VERSION=3.11.14` and `NODE_VERSION=24.24.0`.
- **Secrets** — set `OPENROUTER_API_KEY` to your OpenRouter key and `TMDB_API_KEY` to your TMDB **v3 API key**. FastAPI uses the first to interpret the query and passes the second to the Screenward child. Set these in Render's environment settings.
- **Optional** — `OPENROUTER_MODEL` defaults to `openrouter/free`. Leave `SCREENWARD_ENTRYPOINT` unset for the managed build. Render supplies `PORT`. If your web frontend is on a different origin, set `CORS_ORIGINS` to that origin (comma-separated for multiple origins).

This configuration deploys the API. A separately hosted Expo web build needs `EXPO_PUBLIC_API_URL` set to the Render API origin when building the frontend. For an existing service that also serves Expo, retain its frontend build steps in the Build Command. To persist watchlists across deployments, set `DATABASE_URL` to your PostgreSQL connection string using the `postgresql+psycopg://` scheme, or point SQLite at an attached persistent disk.

Render's Debian runtime supplies Git, Node and npm, and makes uv available to Python services with a root `uv.lock`. The build fetches from GitHub, npm and the Python package index. The running service needs outbound HTTPS to OpenRouter and TMDB. [Render runtime tools](https://render.com/docs/native-runtimes#tools-and-utilities) · [Render uv support](https://render.com/docs/uv-version)

### Diagnosing a deployment

- **Build logs** start with `[render/build]`, the checkout path and the app commit. Look for `[screenward/install]` to see the Node/npm versions, Screenward revision, compilation and installation directory. On failure, the installer prints the stage, command, line and exit code. If a completed build has neither marker, check the service's Build Command and deployed commit.
- **Runtime logs** include an offline probe when FastAPI starts on Render. It reports the app commit, working directory, selected Node executable, entrypoint source and the presence of the server directory, JavaScript file and dependencies. A missing installation directory points to the build command or its output. An existing directory with a missing `dist/index.js` points to an incomplete installation. If `source=SCREENWARD_ENTRYPOINT` appears, check the override in the service's environment.
- **MCP verification** runs during both build and Render startup. Look for `Screenward MCP initialized and all three search tools are available.` This confirms that Node started, the handshake succeeded and Screenward advertised the required search tools. On failure, the probe logs the failing stage and Node startup errors. A failed build check stops deployment. If the startup probe fails, the curated catalogue remains available.
- **Live search** from Discover verifies the OpenRouter and TMDB credentials and outbound access. Search logs show the selected tool and resource count. The offline probe uses a placeholder key and never sends a search query.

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

The curated deck uses a finite local catalogue. Natural-language search retrieves TMDB metadata through Screenward and stores the returned cards for watchlists. Review TMDB attribution and licensing before commercial distribution. This product is not endorsed or certified by TMDB.

The UI uses React Native's built-in Animated/PanResponder and local React state in this first version. Dedicated animation/server-state libraries and URL routing can be introduced as the app grows. PostgreSQL is supported but only SQLite is exercised by the included tests.
