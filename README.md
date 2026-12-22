# Frame

A movie-discovery app for a private group built with **TypeScript, React Native / Expo, and Python / FastAPI**. The same frontend targets Android, iOS, and web.

**Konfiguracja logowania krok po kroku** — [Google, Supabase, Render, pierwsze konto i przebieg logowania](docs/logowanie-google.md).

## First version

- Drag a movie card left to pass or right to save it. Buttons work on every platform; web also supports arrow keys and Z to undo.
- Watchlist combines saved, watched and passed films across approved accounts. Preferences and undo history stay private.
- Genre, runtime, and rating filters with empty-state recovery.
- Natural-language movie search in Discover, with swipeable Screenward results and persistent watchlist actions.
- Discover ranks unvoted titles by popularity, release year and rating, all descending. Likes and passes personalize recommendation descriptions.
- Taste sets the defaults for Discover. Choose **Filters** and then **Search** for temporary changes. Reloading the app restores Taste. A title must match every active group and any selection within each group. VOD includes all access types in Poland.
- Movie detail sheets with synopsis, director, cast, and watchlist actions.
- Responsive desktop layout and mobile bottom navigation.
- Google sign-in through Supabase Auth. Each approved account controls its own movie choices.
- Discover uses a database catalogue imported from TMDB. Movie artwork loads from the TMDB image CDN with a local fallback.

## Database migrations

Alembic manages the SQLite and PostgreSQL schema. The API and database importer require the current revision. Windows startup and the Render start command run upgrades before starting the API. For manual startup, run migrations first. Use the same `DATABASE_URL` in every command. Omit `--env-file .env` when using shell variables only. Without a URL the target is local `frame.db`.

**Before the first upgrade of an existing database**, stop writes and take a backup. Check `uv run --env-file .env alembic current`. If the database has no revision and already contains tables, compare its tables, keys, columns and indexes with [revision 001](migrations/versions/001_initial_frame_schema.py). Only for a matching legacy schema, run the following once before starting the updated service.

```sh
uv run --env-file .env alembic stamp 001
uv run --env-file .env alembic upgrade head
uv run --env-file .env alembic check
```

Never stamp a partial schema or an empty database. For a database containing only standalone catalogue tables, create a fresh migrated database and load the catalogue export there. For a blank database or one already managed by Alembic, use `upgrade head` directly. Migrate the destination before loading SQL exports. Downgrading from 002 to 001 discards localized fields, update timestamps, origins and VOD data. Restore a backup to recover those values.

## Run locally

Requirements: Python 3.11+, uv, Node.js 22.12+ and pnpm 11. Configure Supabase and the allowed accounts in `.env` using [the sign-in guide](docs/logowanie-google.md).

```sh
uv sync --dev
uv run --env-file .env alembic upgrade head
uv run --env-file .env python -m scripts.import_catalogue --limit 1000
pnpm install
pnpm build:web
uv run uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000**. FastAPI serves both the exported frontend and API. API documentation is at `/docs`. Keep the terminal running while using the app.

On Windows, `scripts/start.ps1` starts the built app. `scripts/start.ps1 -Build` also builds it. It detects the bundled Codex Node/pnpm runtime when those tools are not on PATH.

For frontend development, run the API in one terminal and `pnpm web` in another. Expo web uses port 8081 and connects to the API on port 8000 by default.

## Refresh existing movies

After [database migrations](#database-migrations), use the same environment as the API. These commands read existing TMDB IDs, including inactive films. They leave the base texts, import dates, activation status, votes and Screenward results intact.

```sh
uv run --env-file .env python -m scripts.refresh_catalogue --limit 20 --dry-run
uv run --env-file .env python -m scripts.refresh_catalogue --missing-only
uv run --env-file .env python -m scripts.refresh_catalogue --dynamic
uv run --env-file .env python -m scripts.refresh_catalogue --movie-id 11
```

Revision 004 adds the original TMDB language. After upgrading an existing catalogue, run the missing-only command above to populate it for films and series. Unknown languages remain outside specific language filters.

Without flags the command refreshes all extended fields. `--dynamic` updates popularity and Polish availability. `--missing-only` fills unchecked sections. A successful response with no translation or no offers counts as checked. Retry missing translations with a full refresh. Use `--resume` with the same options after interruption or partial failure. Each batch commits up to 20 films. A fresh run replaces the previous refresh checkpoint for that database. Run one catalogue writer at a time.

Movie cards include nullable `title_pl`, `overview_pl`, `tagline_pl`, an array of `origin_countries`, TMDB `popularity` and `vod` keyed by market. A missing `vod.PL` means unchecked. Empty `vod.PL.providers` means no reported offers. Each provider lists its `access_types` (flatrate, free, ads, rent, buy). Display the JustWatch attribution when presenting [TMDB availability](https://developer.themoviedb.org/reference/movie-watch-providers). Screenward-only cards can omit these fields.

## Import movies and TV series

Use the default `--media-type movie` for films or run a separate TV import.

```sh
uv run --env-file .env alembic upgrade head
uv run --env-file .env python -m scripts.import_catalogue --media-type tv --limit 100
```

TV imports use the first air date for year filters and support `--sort-by first_air_date.desc`. Resume with the same options and `--resume`. TV progress is saved separately in `.cache/tmdb-tv-import.json`. Full metadata refreshes update season summaries and status. Repeat the import to refresh cast and episode duration.

Revision 003 stores shared fields such as rating and vote count in `catalogue_movies`. The primary key `series.movie_id` references the catalogue entry. Each row in `seasons` is identified by `(series_id, season_number)`. The `series_creators` table preserves creator order.

Movies keep their positive IDs. TV entries use negated TMDB IDs for recommendations, votes, undo and watchlists. TV cards include `media_type: "tv"`, the original positive `tmdb_id`, and `series` with creators, status, type, last air date, totals and season summaries. Season zero represents specials. Totals come from TMDB. Runtime is per episode, falling back to the last aired episode when needed. Unknown runtimes are eligible with “Any length”. Screenward search remains movie-only. Downgrading to revision 002 deactivates TV titles and drops their series metadata.

### Import options

Set the TMDB **v3 API key** in `TMDB_API_KEY` and use the same `DATABASE_URL` as FastAPI. It defaults to local SQLite in `frame.db`. Run the [database migrations](#database-migrations) before importing. Run the import once per database, then repeat when you want fresh data. Starting the API and building Expo never trigger an import. An empty database shows an empty deck with a refresh button.

```sh
# Validate a sample without publishing or changing the checkpoint.
uv run --env-file .env python -m scripts.import_catalogue --limit 20 --dry-run
# Merge 1000 films (the defaults).
uv run --env-file .env python -m scripts.import_catalogue --limit 1000 --language en-US
# Continue an interrupted import with its original parameters.
uv run --env-file .env python -m scripts.import_catalogue --limit 1000 --language en-US --resume
# Merge the results and save just this batch for manual execution on PostgreSQL.
uv run --env-file .env python -m scripts.import_catalogue --year 2024 --genres "Action|Comedy" --sql exports/2024.sql
# Generate SQL without connecting to the application database.
uv run --env-file .env python -m scripts.import_catalogue --year-from 2010 --year-to 2024 --min-votes 500 --providers Netflix --region PL --sql exports/netflix-pl.sql --sql-only
```

[TMDB Discover](https://developer.themoviedb.org/reference/discover-movie) supplies films released by the import date, including titles marked adult. The importer excludes video entries, deduplicates TMDB IDs, and requests [movie details with credits](https://developer.themoviedb.org/reference/movie-details) for each film. Use `--language pl-PL` for Polish metadata. Genre names stay in English for saved preferences.

New imports always fetch Polish translations, origins, popularity and Polish VOD regardless of discovery filters. Restart checkpoints created before this change without `--resume`.

**Imports add films and refresh existing TMDB IDs.** Other films keep their status and genre associations. The limit counts refreshed IDs too. For filtered searches the importer accepts fewer matches once all pages have been checked. An empty result or failed download leaves the catalogue unchanged. Run one import per checkout at a time. Progress is kept in `.cache/tmdb-import.json` until success. Repeat the same options with `--resume` to continue. A new download replaces the checkpoint.

Use `--sql FILE.sql` to write the current batch before the database transaction. An existing output file is overwritten. Add `--sql-only` to skip the database entirely. Run the entire UTF-8 file in one PostgreSQL session, for example `psql -v ON_ERROR_STOP=1 -f exports/2024.sql` with the target connection configured. The script creates missing catalogue tables and indexes and can be run repeatedly. The final count covers all active movies. Use `--dry-run` separately to test without writing files or database rows.

| Filter | Example | Meaning |
|---|---|---|
| `--year` | `2024` | Primary release year, mutually exclusive with the range options |
| `--year-from`, `--year-to` | `2010`, `2024` | Inclusive bounds, either can be omitted |
| `--genres` | `"Sci-Fi\|Drama"` | English names or TMDB IDs |
| `--exclude-genres` | `"Horror,Documentary"` | Exclude any listed genre |
| `--min-rating`, `--min-votes` | `6.5`, `500` | Minimum average (0–10) and vote count |
| `--max-runtime` | `150` | Maximum minutes |
| `--original-language` | `"en\|pl"` | Any listed original language. Use two-letter codes separated by pipes. |
| `--country` | `US` | Country of origin |
| `--sort-by` | `vote_average.desc` | Defaults to `popularity.desc`. See `--help` for all choices |
| `--providers`, `--region` | `Netflix`, `PL` | Provider names or IDs require a market. Region alone sets the release market |

For example, `uv run --env-file .env python -m scripts.import_catalogue --media-type tv --original-language "en|pl" --limit 100` imports up to 100 English or Polish series in total. For multiple languages the importer filters TMDB results locally before fetching details, so rare languages can require more pages. This filter leaves the metadata language unchanged.

For genres and providers, quote lists and use a comma to require all entries or a vertical bar to match any entry. Provider names come from [TMDB's provider list](https://developer.themoviedb.org/reference/watch-providers-movie-list) for the selected market. Availability may include rental and purchase.

Check `catalogue_size` at `GET /api/health`. It counts all active films, including films excluded by runtime filters or previously rated by the member. FastAPI returns up to 20 recommendations by default, with a maximum of 50 per request. Votes, preferences and undo affect the next query.

## Debug in Cursor or VS Code on Windows

1. Open the **repository folder** containing `.vscode/launch.json`. Check that **Python** and **Python Debugger** from Microsoft are enabled. The web profile uses the built-in JavaScript debugger and Microsoft Edge. If using Grok Build from the terminal, open the same working directory in Cursor or VS Code for the breakpoint UI.
2. On a fresh checkout, run `uv sync --dev` and `pnpm install`. For a quick breakpoint test you can skip sign-in and the web export.
3. In a PowerShell terminal at the project root, run the following command once per Expo session. Leave it running and wait for Metro to show **localhost:8081**. If prompted to switch ports, stop the other Expo session first.

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\debug-web.ps1
   ```

4. Click the gutter or press **F9** on the first `const [session, setSession]` line in `AuthGate` in [App.tsx](App.tsx), and on the return statement in `health()` in [backend/main.py](backend/main.py).
5. Press **Ctrl+Shift+D**, select **Frame: Web + API** and press **F5**. Edge opens the Expo development site. If startup has already passed the first breakpoint, refresh the debug tab. Press **F5** to resume. Once Uvicorn is ready, open [API health](http://127.0.0.1:8001/api/health) in a second tab to hit the Python breakpoint. Inspect `catalogue_size(db)` in the Debug Console and resume to see the JSON response.

For **Frame: API** alone, skip Expo and use the health URL directly. **Frame: Web (Edge)** needs Expo running. The PowerShell script points this Expo session at port 8001 so the ordinary server on 8000 can keep running. Both servers use the same local database by default. To sign in, allow `http://localhost:8081/` in your Supabase redirect URLs and use an approved account in the debug browser.

### Trace a vote

Set breakpoints at `await api.vote(target, action)` in [App.tsx](App.tsx), `const response = await fetch(...)` in [src/api.ts](src/api.ts), and the first `if` in `vote()` in [backend/main.py](backend/main.py). Right-click the fetch breakpoint and choose **Edit Breakpoint** to add the condition `path === '/api/votes'`. Save a movie in Discover. This writes a real vote. Inspect `target`, then `body`, then `value`, pressing **F5** between stops. HTTP crosses processes, so stepping into fetch cannot take you directly to Python.

- **F10** steps over, **F11** steps into, **Shift+F11** steps out. Use **Call Stack** to select a frame and **Variables** to inspect its locals.
- Breakpoints need executable statements. Blank lines, comments and TypeScript types have no runtime instructions. For a hollow breakpoint, wait for the module to load and check that you're using the launched Edge tab on 8081. The exported site on 8000 runs a different bundle.
- **Shift+F5** stops the compound session. Restart it after Python edits. Expo stays up for frontend changes until **Ctrl+C** in its terminal.
- For native-only files such as `src/authPlatform.native.ts`, connect a development app to Metro and use [Expo's native debugging instructions](https://docs.expo.dev/debugging/tools/). The Edge profile covers web only.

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

In **Discover**, type a request such as **„Zwróć mi polskie filmy z 2025 roku, z oceną powyżej 7/10”** and select **Search films**. The language model interprets the request. FastAPI calls Screenward over MCP and reads each movie resource for the card, poster and credits. You can swipe, save, mark as watched and undo just as in the catalogue. **Back to picks** returns to the catalogue recommendations.

Screenward's discovery tool supports original language, year, genre, minimum rating and sorting. Frame treats “polskie filmy” as original language `pl` and displays that choice with the results. An explicit production-country restriction is unsupported. “Powyżej 7” excludes exactly 7.0. The deck contains up to ten matches from Screenward's shortlist, and hides titles already rated by the current profile.

1. Install Git, Bash (Git Bash on Windows), and Node.js 22.12+ with npm. From the project root, build and verify Screenward. The verification uses a placeholder TMDB key and lists tools offline.

   ```sh
   bash scripts/install-screenward.sh
   uv run --locked python -m scripts.check_screenward
   ```

   The installer fetches the pinned commit, compiles TypeScript, and installs the locked production dependencies alongside `vendor/screenward/dist/index.js`. Git ignores this generated directory. Existing installations in `.cache/screenward` and `.cache/screenward-source` still work when the managed directory is absent. To use another build, set `SCREENWARD_ENTRYPOINT` to its entrypoint, either absolute or relative to the repository root. On Windows the backend can use the bundled Codex Node executable when Node is missing from PATH. [Pinned Screenward source](https://github.com/Laksh-star/screenward/tree/ab6aaa05670b4edd8b4cfb9b6fc82470978d7323)

2. Set `OPENROUTER_API_KEY` and the TMDB v3 `TMDB_API_KEY` in the backend environment or project `.env`. By default, `openrouter/free` selects an available free model that supports the search tool. To select a specific free model, set `OPENROUTER_MODEL` to its tool-capable `:free` model ID. Keep both keys server-side. [OpenRouter free models router](https://openrouter.ai/openrouter/free)

3. Run `uv sync` and `uv run --env-file .env alembic upgrade head`, then start the backend with `uv run uvicorn backend.main:app --env-file .env` when using a file. On Windows, `scripts/start.ps1 -Build` builds the frontend and loads the project `.env` automatically. The server starts Screenward on demand.

## Deploy the FastAPI backend to Render

The Free web service builds Screenward and exports the Expo website on every deploy. FastAPI serves the website and API on one origin. Each interpreted search starts a Node subprocess over stdio.

For a Blueprint-managed service, sync the updated `render.yaml`. For a manually created **Python 3 Web Service**, set the command in **Settings → Build & Deploy** and deploy the commit containing the script. Leave **Root Directory** blank to use the repository root. [Render build commands](https://render.com/docs/deploys#build-command)

- **Build Command** — `bash scripts/render-build.sh`
- **Start Command** — `uv run --no-sync alembic upgrade head && uv run --no-sync uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path** — `/api/health`
- **Runtime versions** — `PYTHON_VERSION=3.11.14` and `NODE_VERSION=24.24.0`.
- **Secrets** — set `OPENROUTER_API_KEY` to your OpenRouter key and `TMDB_API_KEY` to your TMDB **v3 API key**. FastAPI uses the first to interpret the query and passes the second to the Screenward child. Set these in Render's environment settings.
- **Optional** — `OPENROUTER_MODEL` defaults to `openrouter/free`. Leave `SCREENWARD_ENTRYPOINT` unset for the managed build. Render supplies `PORT`. If your web frontend is on a different origin, set `CORS_ORIGINS` to that origin (comma-separated for multiple origins).

Set the public Supabase URL and publishable key before building, and the allowed Supabase user UUIDs on the backend. Set `DATABASE_URL` to the PostgreSQL connection URL on Render. [Free Render Postgres databases expire 30 days after creation](https://render.com/docs/free#30-day-limit). [Authentication and database setup](docs/logowanie-google.md)

### Seed production from a local SQLite catalogue

For an existing local catalogue, run `uv run python -m scripts.export_catalogue` on your workstation. It reads `frame.db` in read-only mode and writes `exports/frame-catalogue.sql` (excluded from Git). This step needs no TMDB access. Use `--source` and `--output` to choose other paths.

1. Check that the Render service's `DATABASE_URL` points at persistent PostgreSQL. Connect your SQL client to that same database and schema with the application role. From outside Render use the [external connection details](https://render.com/docs/postgresql-creating-connecting#external-connections).
2. Execute the entire UTF-8 file in one session, preferably before switching the web service to the new version. In an open `psql` session you can use `\set ON_ERROR_STOP on` followed by `\i 'C:/path/to/exports/frame-catalogue.sql'`. The script stages active movies, genres, origins and VOD offers in temporary tables and merges them in one transaction. Run Alembic first on the target database. Other films and member data are untouched. A failed transaction can be rolled back and retried.
3. Deploy the linked branch on Render. The startup command upgrades versioned databases before launching FastAPI. Until the first import the deck is empty. Check the returned `active_movies` count against `GET /api/health` → `catalogue_size` and reload Discover. No restart is required after the SQL import.

For a new selection fetched directly from TMDB, use the [catalogue importer](#import-the-movie-catalogue) with the target database URL. Other films retain their previous status.

Render's Debian runtime supplies Git, Node and npm, and makes uv available to Python services with a root `uv.lock`. The build fetches from GitHub, npm and the Python package index. The running service needs outbound HTTPS to OpenRouter and TMDB. [Render runtime tools](https://render.com/docs/native-runtimes#tools-and-utilities) · [Render uv support](https://render.com/docs/uv-version)

### Diagnosing a deployment

- **Build logs** start with `[render/build]`, the checkout path and the app commit. Look for `[screenward/install]` to see the Node/npm versions, Screenward revision, compilation and installation directory. On failure, the installer prints the stage, command, line and exit code. If a completed build has neither marker, check the service's Build Command and deployed commit.
- **Runtime logs** include an offline probe when FastAPI starts on Render. It reports the app commit, working directory, selected Node executable, entrypoint source and the presence of the server directory, JavaScript file and dependencies. A missing installation directory points to the build command or its output. An existing directory with a missing `dist/index.js` points to an incomplete installation. If `source=SCREENWARD_ENTRYPOINT` appears, check the override in the service's environment.
- **MCP verification** runs during both build and Render startup. Look for `Screenward MCP initialized and all three search tools are available.` This confirms that Node started, the handshake succeeded and Screenward advertised the required search tools. On failure, the probe logs the failing stage and Node startup errors. A failed build check stops deployment. If the startup probe fails, the database catalogue remains available.
- **Live search** from Discover verifies the OpenRouter and TMDB credentials and outbound access. Search logs show the selected tool and resource count. The offline probe uses a placeholder key and never sends a search query.

## Android and iOS

For installed apps, use a build with Frame's `frame://login-callback` scheme and a reachable HTTPS API. The mobile browser uses the regular web deployment. [Native build and callback setup](docs/logowanie-google.md#uruchomienie-lokalne-i-telefony)

Native JavaScript bundles can be checked on Windows using `pnpm build:native`. This is not a substitute for device testing.

## Persistence and configuration

The backend defaults to `frame.db` (SQLite), which survives server restarts and is ignored by Git. For PostgreSQL, `DATABASE_URL` accepts `postgresql://`, `postgres://` and `postgresql+psycopg://` URLs. Set backend variables in the shell or start uvicorn with `--env-file .env`.

`CORS_ORIGINS` is a comma-separated allowlist; defaults allow the local Expo web app. `EXPO_PUBLIC_API_URL` is compiled into the frontend, so rebuild after changing it. With this variable unset, an exported web app uses its own origin.

FastAPI uses the verified Supabase user ID (`sub`) to find the same profile across sessions and devices. **Pass**, **Watch it** and **Seen it** save one current choice per account and movie, including search results. **Undo** affects only that account.

The importer and API check the Alembic revision before using the database. The demo JSON has been removed. There is no backfill of demo cards. History entries without a matching catalogue or Screenward card are ignored.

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
- `backend/main.py`: FastAPI endpoints, preferences, voting and undo.
- `backend/db.py`: shared SQLAlchemy configuration and models.
- `backend/catalogue.py`: database-backed cards, filtering and recommendation ranking.
- `backend/tmdb.py` and `scripts/import_catalogue.py`: TMDB client and resumable catalogue import.
- `backend/tests/`: API integration tests with an isolated database.

## Scope and next steps

Before a public release, add sharing controls for separate groups, rate limits, operational monitoring, and production hosting.

Natural-language search stores Screenward results separately for watchlists. Search results do not enter Discover unless imported. The approved [TMDB logo](https://www.themoviedb.org/about/logos-attribution) and notice appear in the footer of each main tab, under About Frame on Taste. Review [TMDB licensing](https://developer.themoviedb.org/docs/faq) before commercial distribution.

The UI uses React Native's built-in Animated/PanResponder and local React state in this first version. Dedicated animation/server-state libraries and URL routing can be introduced as the app grows.
