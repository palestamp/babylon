# CLAUDE.md

Babylon is a Django personal library manager (books, reviews, market items): one app, `library`, under `webapp/`. SQLite, HTMX + Bootstrap 4 templates, a DRF JSON API for books.

## Git
- NEVER add a `Co-Authored-By` trailer or any AI attribution to commits or PR descriptions. Check the commit message before running `git commit`.

## Python checks
Before committing Python changes, run the full local CI set: `ruff check .`, `ruff format --check .`, `mypy .` and the test suite. New tests must pass mypy too: no untyped dict access and no KeyError-prone assertions. Respect the query-budget tests.

## Environment
- macOS: use BSD-compatible commands. Do not use `sed -i` with newlines in replacements. Prefer the Edit tool for multi-line edits. Quote globs in zsh.


## Commands

IMPORTANT: all manage.py commands MUST be run from `PROJECT_ROOT/webapp`. Dev mode (`DJANGO_DEVELOPMENT=1`) uses `webapp/db.sqlite3`; production uses `/var/opt/babylon/db.sqlite3`.

```bash
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate
DJANGO_DEVELOPMENT=1 uv run python manage.py makemigrations
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver
DJANGO_DEVELOPMENT=1 uv run python manage.py test library planner webapp   # tests live in each app's tests/ package; webapp/tests/ covers the project shell (Home, header, shared assets)

# Browser tests (Playwright/Chromium, skipped by default; one-time: uv run playwright install chromium)
BROWSER_TESTS=1 DJANGO_DEVELOPMENT=1 uv run python manage.py test library.test_browser planner.test_browser webapp.test_browser   # BROWSER_HEADED=1 to watch

DJANGO_DEVELOPMENT=1 uv run mypy . --config-file=../pyproject.toml   # clean (0 errors): keep it that way
uv run ruff check . && uv run ruff format --check .                    # lint + format (the only formatter; CI enforces both)

# Setup helpers
DJANGO_DEVELOPMENT=1 DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@example.com --username admin
DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token admin   # token for the GraphQL API and the MCP server
DJANGO_DEVELOPMENT=1 uv run python manage.py create_mcp_client            # OAuth client id/secret for the claude.ai connector
./dev-reset.sh   # delete the dev DB, migrate, create admin/admin (run from webapp/)
uv run python manage.py runserver 0.0.0.0:8921                           # production-like
```

## Architecture

- `library/models.py`: `Book`, `Review`, `Work`, `List`/`ListAssignment`, `BookEmbedding`, `BookRecommendation`, `ImageData`.
- `planner/`: one generic `Series` (single / recurring rrule / chain of ordered `Step`s) with a priority. `services/scheduler.py`: `plan()` is a pure function (higher priority takes time first; a losing occurrence is suppressed, a chain step moves to the next free slot inside the chain's weekdays/window and its tail follows), `replan()` stores the step times and must run after every write (the admin does it; no signals). Moving a step = setting `Step.pinned_not_before`. A step with `splittable` may be cut into `StepPart`s (one calendar event each, finished per part) when that finishes it sooner than one slot; non-splittable steps stay whole. A chain with `spread` and a deadline is front-loaded: a day takes up to `ceil(steps left / allowed days left)` of its steps, placed as early as possible, so the last day gets the remainder (`_pacing`: worked out day by day on every plan, so following the plan changes nothing and it adapts when you fall behind; a step it would make late ignores it). Steps and chains have `not_before` / `deadline` (a missed deadline still places the step and flags it `late`); a series marked `draining` lives under the energy economy (`Limits`; unmarked series are never limited or made to rest): its chain steps are limited to `PLANNER_MAX_BLOCK_MINUTES` per block (a non-splittable step longer than that is flagged with a reason, not placed) and `PLANNER_MAX_DAILY_MINUTES` per local day (Work and other fixed events don't use the budget), and every draining block earns `PLANNER_REST_MINUTES_PER_HOUR` of rest before the next draining one, even across a short event (a fixed event counts as at most a full block, 2 h when the block limit is off; `_Busy.rested`, `next_draining`); deadlines come before priority (`_meet_deadlines`: when a step would be late its chain, or it together with the chains it waits for, is tried ahead of the chains in its way, never ahead of a fixed event that outranks it or a chain it waits for; the first order with fewer late steps is kept, at most `MAX_TRIES` orders; a tie keeps the priority order); finished work is history (never deleted, always counts for rest and the day's budget); what you placed by hand is **manually moved** and the scheduler leaves it alone until you unmark it: a part (`StepPart.committed`, any unfinished part of an open step, set by "move to", the week's drag and drop, commit or start now; refused before the work in front of it) or an occurrence (`Skip.moved_to`, singles too; `Skip.duration_minutes` is a resized one, set by dragging a block's bottom edge on the week, which for a part changes the step's `duration_minutes`; only a changed start is manual, a length-only `Skip` has `moved_to == original_start` and is planned normally: `_is_moved`); `_reserve_manual` reserves all of them first in every `_serve`, so they win over higher priority (the loser shows `overridden by <title>`), and a part that is under way also keeps its time; finishing a part or step means it ended when ticked (`editing.set_done`); a chain may `depends_on` other chains and is planned after their projected end (series are served by priority, but a chain after the ones it waits for). Priorities are edited as dense rows in the Priorities block of `/planner/settings/` (posted to `/planner/priorities/`, whose GET redirects there; `services/priorities.py`: `place` moves a series onto a row or into a new one and renumbers N..1); the global settings are a table on `/planner/settings/` (`services/config.py`: stored `Setting` rows win over the environment defaults, read once per plan). Agenda and week items have a `⋯` menu (`partials/item_menu.html`; the week opens it in a panel): actions act on `scheduler.next_part_pks` (first unfinished part of each chain's first open step) and forms carry a `next` path that `views._back_to` honours only for `/planner/...` (`start_part`, `postpone_step`, `postpone_occurrence` in `editing.py`); the agenda's Today card is `views._today_card`. Plan output also carries explanations: `PartPlan.why` / `Occurrence.why` (built in `_place_chain` from the binding lower bound, or `_why_later` for what was in the way; `_Busy` keeps an owner label per interval) and `Plan.notes` (capacity against the deadline from `_free_time`, plus what `_meet_deadlines` tried); `scheduler.record_moves()` collects the steps a re-plan moved and `views.reports_moves` turns them into the "Plan updated" message; the freeze horizon (`Limits.freeze`, setting `freeze_hours`) makes `_held` keep near parts where they are. The planner has its own LaTeX-style stylesheet (`planner/static/planner/css/planner.css`: ink on paper plus one accent, no series colours, Computer Modern from the KaTeX fonts in `planner/static/planner/fonts/`). Steps are re-arranged with `editing.move_step_to` / `add_step(after=)` (places renumbered densely; steps up to the last one with finished work are a fixed prefix). Every writing view is `@undoable(label)`: `services/history.py` saves what you chose (`capture()`: series with `depends_on`, steps, parts, skips, settings) as a `Revision` when its `fingerprint` (without what `replan` rewrites) changed, keeps the last 30, and `undo` restores it with the original ids and re-plans (an Undo button in the message, Cmd/Ctrl+Z, no redo). The week page (`/planner/week/`) is a pure layout of the same plan (`services/weekview.py`: 06:00-24:00, block size proportional to duration, no JavaScript). Pages (agenda, series, steps) call `services/editing.py` (write, then `replan`; steps finish in order); is a separate app from the library: its own header tabs (agenda, week, settings) on the shared shell `webapp/templates/app_base.html` (which the library's `base.html` also extends), reached from Home (`/`, a page with one link per app); it uses the shared `BootstrapFormMixin` from `webapp/forms.py`; two-way Google Calendar sync is planned (`Step.google_event_id`/`google_etag` are reserved).
- `library/services/`: business logic (`book_events`, `book_lifecycle`, `library_stats`, `book_search`, `semantic_recommender`, `lists`, ...). Keep views thin; put new logic here.
- `library/graphql/`: read-only Strawberry API at `library/api/graphql/` (token or session auth; GraphiQL in dev; the only API, the old books JSON API is gone). Resolvers prefetch so queries stay constant per request.
- `library/mcp/`: read-only MCP server at `library/mcp` for the claude.ai connector (stateless JSON-RPC view; tools in `tools.py`, TSV output in `format.py`, bearer auth in `auth.py`). Auth is OAuth (django-oauth-toolkit, only the metadata/authorize/token/revoke routes in `webapp/urls.py`, PKCE S256, scopes `library:read`/`library:write`) or an `ApiToken` (read-only); sessions are never accepted. `services/catalogue.py` turns the library into rows (a constant number of queries, filtered in memory) and `services/matching.py` does the cross-script fuzzy lookup (`LibraryIndex`). Ownership state (owned / given away / read-not-owned / wanted) is `ownership_state_expr()` in `services/book_status.py`. A tool returns facts only, never a ranking; add a tool by appending to `TOOLS` with a description that states units and values, and put its query budget in `test_query_budgets`.
- `library/views/` (one module per area: books, works, lists, reviews, images, stats, jobs; names re-exported in `__init__`) + `urls.py`; forms are ModelForms with Bootstrap classes from `BootstrapFormMixin`; templates in `library/templates/library/` (`partials/` for HTMX fragments); styles in `static/library/css/site.css`.
- Long work runs as a background `Job` (`services/jobs.py`): `start_job(kind, user, work)` runs `work(progress)` in a thread pool of the web process and returns at once; the view redirects to `jobs/<id>`, which polls `job_status` (HTMX) and `HX-Redirect`s when done. Progress/errors live in the `Job` row; an interrupted job is failed after `JOB_STALE_SECONDS`; `purge_jobs` (daily in the entrypoint) deletes finished ones. Tests set `JOBS_EAGER` to run inline. Only book creation uses it so far.
- Authentication is required for every view except login (`LoginRequiredMiddleware`).

## GraphQL API samples

`POST /library/api/graphql/` with `Authorization: Token <token>` (see `generate_api_token`) or a session. Fields are camelCase; `books` takes `search` (library search syntax), `owned`, `sold`, `read`, `list` (slug), `limit`, `offset`.

```bash
curl -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"query": "{ books(owned: true, limit: 5) { title author averageRating reviews { rating dateRead } lists { slug } } }"}' \
  http://127.0.0.1:8000/library/api/graphql/
```

```graphql
{ books(search: "#own @fiction") { id title isOwned isSold isRead } }   # search string
{ book(id: 1) { title works { title numberOfPages } recommendations { similarityScore recommendedBook { title } } } }
{ lists { name slug } }
{ list(slug: "favourites") { name books { title } } }
{ reviews(bookId: 1) { rating review dateRead } }
```

## Domain model

- A book is **purchased** (`purchase_date` set), **owned** (purchased and not sold) or **sold** (`sale_date` + `sale_price`, in cents like `purchase_price`). Defined once in `library/ownership.py` (`purchased_q` / `owned_q` / `sold_q`, optional relation prefix such as `"book__"`) and exposed as `Book.objects.purchased()/owned()/sold()`. Use them instead of hand-written `purchase_date__isnull` / `sale_date__isnull` filters. `#own` and `#sold` in search use them too.
- Sold books stay in the library (dimmed) but leave owned size, pages and unread value. They still count as read, and total spent is net of sale proceeds.
- `services/book_lifecycle.py` (`BookLifecycle`) holds the rules for owned / unread / left-the-backlog on a given day (a book leaves the backlog once: first read or sold unread, whichever is first; a same-day read counts as read). `services/library_stats.py` only aggregates on top of it, and `library_cost_graph` in `views.py` only assembles context. Change the rules in the lifecycle, not in individual stats.
- The reading budget (`services/reading_budget.py`, off without `READING_BUDGET_START`) is display-only on the stats page: finished reads earn pages x rate x a hidden HMAC factor into a hidden pot, released on random paydays; purchases subtract, sales refund. Recomputed from data, nothing stored; keep the pot out of the UI (it would reveal each factor).
- Book "events" (purchase, read, sold) are synthetic: `services/book_events.py` builds them from model fields and `partials/book_event.html` renders them. A new event type needs both.

## Gotchas

- Settings come from env vars (table in README "Configuration"). Without `DJANGO_DEVELOPMENT=1` `DJANGO_SECRET_KEY` is required and `DEBUG` is off; CI runs `check --deploy` with a dummy production env, keep it warning-free.

- Frontend is Bootstrap 4 (the base section of `webapp/static/webapp/css/site.css`, the stylesheet every app shares), not 5: classes like `badge bg-secondary` do nothing. The base section is pruned to the classes templates use, so a valid Bootstrap 4 class that isn't used yet may need its rules restored.
- Dev static files have no cache headers; hard-refresh when a CSS change doesn't show. Production serves hashed files via WhiteNoise (`webapp/storage.py`, needs `collectstatic`); `/healthz` is answered by `HealthCheckMiddleware` before login/host checks.
- The Docker image (port 8000) runs `docker-entrypoint.sh`: migrate, chown the data dir, drop to a non-root user, gunicorn. Changing the port or env vars needs a matching change in the runtipi-appstore repo (`apps/babylon`).
- `Book.save` is plain: no network. Callers trigger side effects explicitly after saving, outside any transaction, and only when the field changed: `book_images.refresh_cover(book)` (one download for thumbnail + border color; when `image_link` changed) and `book_embedder.refresh_embedding(book)` (OpenAI; when `embedded_values` changed). Both log failures instead of raising; without `OPENAI_API_KEY` embedding is skipped silently.
- SQLite runs in WAL with `transaction_mode: IMMEDIATE`; restore with `restore_database` / `check_database` (`services/database_backup.py`); back up with SQLite's `.backup`, never by copying the `.sqlite3` file alone (the `-wal` file holds recent writes). The app makes no backups itself; the Docker entrypoint runs `clearsessions` and `purge_jobs` daily.
- Never hold `transaction.atomic()` across a network call (SQLite allows one writer): wrap only the DB writes, use `bulk_create`/`bulk_update` for multi-row writes, and page commands with a `pk__gt` cursor, not sliced offsets.
- Embeddings are stored as unit-length float32 BLOBs (`BookEmbedding.set_vector`); `SemanticRecommender` does one NumPy matrix product. Viewing a book never writes: recommendations are regenerated when the book's embedding changes (`BookEmbedder`, skipped if `input_hash` is unchanged; list add/remove re-embeds) or via the `generate_recommendations` command / button.
- `#about:"text"` in search is semantic (`services/semantic_search.py`): the query is embedded (one OpenAI call, LRU-cached), compared with the process-cached `embedding_index()` (reloaded when `BookEmbedding` count/`updated_at` change; only the current `AI_EMBEDDING_MODEL`), and `Book.objects.search` turns the hits into `semantic_score` ranking. `BookSearch.query` never calls the network: callers pass `semantic={text: {id: score}}` (negated `#about` is looked up too, to exclude, but doesn't rank). Without a key or on failure a term matches nothing. `SemanticRecommender` has its own uncached loader.
- Cover blobs live in `ImageData` (SQLite). Any queryset whose books render `thumbnail_url`/`cover_url` must use `Book.objects.with_cover()` (or `defer_cover_blobs(prefix)` when joining through a relation), else each book triggers a query loading both full images. Templates use the annotated `avg_rating` (and `image_updated_at` for cover urls), not `average_rating()`.
- All OpenAI access goes through `library/services/ai/` (`get_client`, `embed`, `complete`; settings `OPENAI_*` / `AI_*`; prompts in `ai/prompts.py`, with book data only in the user message). It raises `AIUnavailable` for a missing key or a failed call; check `ai_enabled()` before offering AI features. `BookEmbedder.generate_embeddings_batch` sends one request per `AI_EMBEDDING_BATCH_SIZE` books. Tests patch `library.services.ai.client.OpenAI` and use `override_settings(OPENAI_API_KEY=...)`.
- Outbound HTTP goes through `library/http_client.get` (timeout, retries, `raise_for_status`); never call `requests.get` directly (a test greps for it). Set `BABYLON_CONTACT_EMAIL` for the Open Library User-Agent.
- `ALLOWED_HOSTS` doesn't include `localhost`; use `127.0.0.1` (or `HTTP_HOST="127.0.0.1"` with the test client in `manage.py shell`).
- Text search runs on `book_fts`, a raw SQLite FTS5 table (migration 0028) that SQL triggers keep in sync with books, works, list names and list assignments. Django doesn't know the table: making another field searchable needs a migration that recreates the triggers and reindexes. `ё` is folded to `е` in the index (and in `BookSearch._fts_match`) because the tokenizer doesn't.
- Migrations that make SQLite rebuild `library_book` (constraints, most AlterFields) break the `book_fts` triggers: drop them first and recreate after, as in migration 0030. `Book.language_code` is NULL, `""` or two lowercase letters (CheckConstraint); `populate.models.to_language_code` maps names/ISO codes to it, unknown → `None`.
- Migrations are numbered per branch: after merging or pulling `main`, check for two `00NN` files with the same number and renumber yours (update its `dependencies`).

## Workflow

- Browser tests: subclass `BrowserTestCase` (`webapp/harness.py`, logged-in `self.page`; `library/browser.py` adds the book builders) with `@browser_test` in the app's `test_browser/` package (`library`, `planner`, `webapp`); run them for UI/HTMX changes.
- mypy config is `[tool.mypy]` in `pyproject.toml` only. `check_untyped_defs` is global; `disallow_untyped_defs` is enabled in `[[tool.mypy.overrides]]` for every module except migrations and tests: annotate every function. Avoid new `# type: ignore`; justify and comment the ones that remain.
- CI enforces a coverage floor (`fail_under` in `[tool.coverage.report]`; unit tests only): `uv run coverage run --rcfile=../pyproject.toml manage.py test library planner webapp && uv run coverage report --rcfile=../pyproject.toml`.
- Each app keeps its own tests (`library/tests/`, `planner/tests/`), browser tests (`<app>/test_browser/`) and query budgets (`<app>/tests/test_query_budgets.py`, based on `QueryBudgetCase` in `webapp/harness.py`); nothing of one app lives in the other, and what is shared (`webapp/forms.py`, `webapp/templates/`, `webapp/static/webapp/`, `webapp/harness.py`) belongs to the project and is tested in `webapp/tests/`. Library test kinds, all under `library/tests/` except browser tests: **domain/service** tests per module (`test_stats`, `test_lists`, `test_search`, ...), **view/HTMX** tests via the Django client (`test_views_*`, `test_list_views`, `test_book_edit`), **GraphQL** (`test_graphql`), **offline external-service** tests with OpenAI/HTTP patched (`test_openai_services`, `test_populate*`, `test_recommender`), **command/backup** tests, **query budgets** (`test_query_budgets`) and **browser** tests (`library/test_browser/`, opt-in). Query counts live only in `test_query_budgets`: each asserts a constant count as data grows plus a ceiling; don't add ad-hoc `assertNumQueries` elsewhere, and put new hot paths there.
- Run the tests and mypy before calling work done; add tests under the app's `tests/` (library builders `make_book`, `make_review`, `make_list` in `tests/factories.py`) for behavior changes.
- Commits follow Conventional Commits, with no co-author / "generated by" trailers.
- Releases: only the manual `Release` workflow (`gh workflow run release.yaml -f bump=auto`): bumps `pyproject.toml`, tags, creates the release and publishes the Docker image (`<version>` + `latest`). Merges to `main` don't release.
- CI (`.github/workflows/ci.yaml`) runs lint, mypy, tests (3.14), migration drift + `uv lock --check`, `pip-audit`, `check --deploy`, a Docker build and browser tests (on PRs touching UI code, always on `main`/nightly). Actions are pinned by SHA; Dependabot keeps them current.
- A hook reminds you to review this file after commits touching models, services, migrations, settings, deps or commands. Update it only for durable changes, and keep it short.
