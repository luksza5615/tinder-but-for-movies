# Frame

A movie-discovery app for a private group built with **TypeScript, React Native / Expo, and Python / FastAPI**. The same frontend targets Android, iOS, and web.

**Konfiguracja logowania krok po kroku** — [Google, Supabase, Render, pierwsze konto i przebieg logowania](docs/logowanie-google.md).

## First version

- Drag a movie card left to pass or right to save it. Buttons work on every platform; web also supports arrow keys and Z to undo.
- Watchlist combines saved, watched and passed films across approved accounts. Preferences and undo history stay private.
- Genre, runtime, and rating filters with empty-state recovery.
- Natural-language movie search in Discover, with swipeable Screenward results and persistent watchlist actions.
- Recommendations learn genre affinity from likes and passes. Watched does not imply liked.
- Movie detail sheets with synopsis, director, cast, and watchlist actions.
- Responsive desktop layout and mobile bottom navigation.
- Google sign-in through Supabase Auth. Each approved account controls its own movie choices.
- A curated 24-film demo catalogue works without API keys. Movie artwork loads from TMDB, with a local visual fallback if unavailable.

## Run locally

Requirements: Python 3.11+, uv, Node.js 22.12+ and pnpm 11. Configure Supabase and the allowed accounts in `.env` using [the sign-in guide](docs/logowanie-google.md).

```sh
uv sync --dev
pnpm install
pnpm build:web
uv run uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000**. FastAPI serves both the exported frontend and API. API documentation is at `/docs`. Keep the terminal running while using the app.

On Windows, `scripts/start.ps1` starts the built app. `scripts/start.ps1 -Build` also builds it. It detects the bundled Codex Node/pnpm runtime when those tools are not on PATH.

For frontend development, run the API in one terminal and `pnpm web` in another. Expo web uses port 8081 and connects to the API on port 8000 by default.

## Watchlist

Choose **Saved**, **Watched** or **Passed**. Each category opens with no filter selected and shows each film once in the order below. Select **Both**, **Yours** or **Your beloved** to narrow the list. Select the active filter again to clear it. You can search by title in any view.

| Category | Both | Yours | Your beloved |
| --- | --- | --- | --- |
| Saved | Matched with beloved | Saved by you | Saved by beloved |
| Watched | Watched by both | Watched by you | Watched by beloved |
| Passed | Passed by both | Passed by you | Passed by beloved |

**Both** means you and at least one other approved member made the same choice. **Yours** and **Your beloved** show choices made only by you or only by other members, respectively. If you watched a film and another member passed on it, it appears as **Watched by you** in Watched and **Passed by beloved** in Passed.

In Watchlist, open a film and choose **Save** to add it to your list. **Unsave** clears your save and lets the film appear in Discover again. **Pass** puts the film in **Passed** and removes it from your saves. You can undo these actions. Films still saved by another member remain in **Saved** under **Your beloved**.

All accounts in `SUPABASE_ALLOWED_USER_IDS` share their current choices, including previously watched and passed films and Screenward results. Opening Watchlist or pressing refresh calls `GET /api/watchlist/activity`, which groups other members’ films by action without returning account identifiers. In a small group, members may still infer who made a choice. Changes only affect your own account. Removing a member from the allowlist excludes their choices from future requests.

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

The Free web service builds Screenward and exports the Expo website on every deploy. FastAPI serves the website and API on one origin. Each interpreted search starts a Node subprocess over stdio.

For a Blueprint-managed service, sync the updated `render.yaml`. For a manually created **Python 3 Web Service**, set the command in **Settings → Build & Deploy** and deploy the commit containing the script. Leave **Root Directory** blank to use the repository root. [Render build commands](https://render.com/docs/deploys#build-command)

- **Build Command** — `bash scripts/render-build.sh`
- **Start Command** — `uv run --no-sync uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path** — `/api/health`
- **Runtime versions** — `PYTHON_VERSION=3.11.14` and `NODE_VERSION=24.24.0`.
- **Secrets** — set `OPENROUTER_API_KEY` to your OpenRouter key and `TMDB_API_KEY` to your TMDB **v3 API key**. FastAPI uses the first to interpret the query and passes the second to the Screenward child. Set these in Render's environment settings.
- **Optional** — `OPENROUTER_MODEL` defaults to `openrouter/free`. Leave `SCREENWARD_ENTRYPOINT` unset for the managed build. Render supplies `PORT`. If your web frontend is on a different origin, set `CORS_ORIGINS` to that origin (comma-separated for multiple origins).

Set the public Supabase URL and publishable key before building, and the allowed Supabase user UUIDs on the backend. Set `DATABASE_URL` to the PostgreSQL connection URL on Render. [Free Render Postgres databases expire 30 days after creation](https://render.com/docs/free#30-day-limit). [Authentication and database setup](docs/logowanie-google.md)

Render's Debian runtime supplies Git, Node and npm, and makes uv available to Python services with a root `uv.lock`. The build fetches from GitHub, npm and the Python package index. The running service needs outbound HTTPS to OpenRouter and TMDB. [Render runtime tools](https://render.com/docs/native-runtimes#tools-and-utilities) · [Render uv support](https://render.com/docs/uv-version)

### Diagnosing a deployment

- **Build logs** start with `[render/build]`, the checkout path and the app commit. Look for `[screenward/install]` to see the Node/npm versions, Screenward revision, compilation and installation directory. On failure, the installer prints the stage, command, line and exit code. If a completed build has neither marker, check the service's Build Command and deployed commit.
- **Runtime logs** include an offline probe when FastAPI starts on Render. It reports the app commit, working directory, selected Node executable, entrypoint source and the presence of the server directory, JavaScript file and dependencies. A missing installation directory points to the build command or its output. An existing directory with a missing `dist/index.js` points to an incomplete installation. If `source=SCREENWARD_ENTRYPOINT` appears, check the override in the service's environment.
- **MCP verification** runs during both build and Render startup. Look for `Screenward MCP initialized and all three search tools are available.` This confirms that Node started, the handshake succeeded and Screenward advertised the required search tools. On failure, the probe logs the failing stage and Node startup errors. A failed build check stops deployment. If the startup probe fails, the curated catalogue remains available.
- **Live search** from Discover verifies the OpenRouter and TMDB credentials and outbound access. Search logs show the selected tool and resource count. The offline probe uses a placeholder key and never sends a search query.

## Android and iOS

For installed apps, use a build with Frame's `frame://login-callback` scheme and a reachable HTTPS API. The mobile browser uses the regular web deployment. [Native build and callback setup](docs/logowanie-google.md#uruchomienie-lokalne-i-telefony)

Native JavaScript bundles can be checked on Windows using `pnpm build:native`. This is not a substitute for device testing.

## Persistence and configuration

The backend defaults to `frame.db` (SQLite), which survives server restarts and is ignored by Git. For PostgreSQL, `DATABASE_URL` accepts `postgresql://`, `postgres://` and `postgresql+psycopg://` URLs. Set backend variables in the shell or start uvicorn with `--env-file .env`.

`CORS_ORIGINS` is a comma-separated allowlist; defaults allow the local Expo web app. `EXPO_PUBLIC_API_URL` is compiled into the frontend, so rebuild after changing it. With this variable unset, an exported web app uses its own origin.

FastAPI uses the verified Supabase user ID (`sub`) to find the same profile across sessions and devices. **Pass**, **Watch it** and **Seen it** save one current choice per account and movie, including search results. **Undo** affects only that account.

Existing SQLite and PostgreSQL databases need no schema migration. Each account starts with a fresh profile. Votes on the former shared profile (`default`) and anonymous device profiles have no verified owner, so they remain in the database separately.

## Verify

```sh
uv run pytest -q
node --experimental-strip-types --test tests/watchlist.test.mjs
pnpm typecheck
pnpm build:web
```

Backend tests cover signed tokens, membership, isolation between accounts and legacy profiles, persistence, concurrent votes, undo, filtering and ranking. They use temporary SQLite files by default. To run the same API tests on PostgreSQL, set `TEST_POSTGRES_URL` to a test database where the role can create schemas. Each test creates and removes its own schema.

## Project layout

- `App.tsx`: universal UI, navigation, gesture deck, detail sheets, watchlist, and filters.
- `src/auth.ts`: Supabase session lifecycle and Google OAuth callbacks.
- `src/api.ts`: typed API client with session access tokens.
- `backend/auth.py`: access-token verification and membership checks.
- `backend/main.py`: FastAPI endpoints, SQLAlchemy persistence, and recommendation ranking.
- `backend/catalogue.json`: curated demo films; ratings are static sample values, not a live feed.
- `backend/tests/`: API integration tests with an isolated database.

## Scope and next steps

Before a public release, add sharing controls for separate groups, rate limits, migrations (schema creation currently uses SQLAlchemy `create_all`), operational monitoring, and production hosting.

The curated deck uses a finite local catalogue. Natural-language search retrieves TMDB metadata through Screenward and stores the returned cards for watchlists. Review TMDB attribution and licensing before commercial distribution. This product is not endorsed or certified by TMDB.

The UI uses React Native's built-in Animated/PanResponder and local React state in this first version. Dedicated animation/server-state libraries and URL routing can be introduced as the app grows.
