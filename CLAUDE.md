# CLAUDE.md

Babylon is a personal Django project with five apps under `webapp/`: `library` (books and reviews), `planner` (a calendar planner), `training` (a weightlifting tracker), `lexicon` (Dutch and English dictionaries, and the words saved from them) and `herodotus` (historical events on a timeline), plus `tasks` (the background worker, admin only). SQLite, HTMX + Bootstrap 4 templates, a read-only GraphQL API for the library.

## Where the details are

Each area keeps its own CLAUDE.md, loaded when you work in that folder. Read it before changing that area, and keep durable changes there, not here. What only matters for some files of an area is a rule in `.claude/rules/` with `paths:` (the planner's pages and Google import), named in the area's CLAUDE.md.

| Folder | What its CLAUDE.md covers |
|---|---|
| `webapp/library/` | models, domain rules (owned/sold, lifecycle, budget), per-person reading data and roles, search/FTS, covers, embeddings, OpenAI, GraphQL, library MCP tools, test kinds |
| `webapp/planner/` | map of its modules and docs, the model in short, solver and golden tests, what every change goes through, wording, MCP tools; its pages and Google import are rules in `.claude/rules/` |
| `webapp/training/` | plan vs log, per-person ownership, sessions, muscles and recovery, mobile-first UI, training MCP tools |
| `webapp/lexicon/` | a database per dictionary and the router, the import (sources, order, licences), search, conjugation, saved words and their review, Google Translate |
| `webapp/herodotus/` | events and their dates, canvases and saved searches, the search language, the REST API's access, the TypeScript client in `clients/herodotus` |
| `webapp/tasks/` | background worker, scheduled and person-started tasks |
| `webapp/webapp/mcp_server/` | the MCP server every app's tools share: auth, scopes, forms, adding a tool |
| `webapp/webapp/admin_panel/` | the admin: sections, secrets, look |

## Git
- NEVER add a `Co-Authored-By` trailer or any AI attribution to commits or PR descriptions. Check the commit message before running `git commit`.
- Commits follow Conventional Commits.

## Python checks
Before committing Python changes, run the full local CI set: `ruff check .`, `ruff format --check .`, mypy and the test suite (commands below). New tests must pass mypy too: no untyped dict access and no KeyError-prone assertions. Respect the query-budget tests.

## Environment
- macOS: use BSD-compatible commands. Do not use `sed -i` with newlines in replacements. Prefer the Edit tool for multi-line edits. Quote globs in zsh.

## Commands

Run all manage.py commands from `PROJECT_ROOT/webapp`. Dev mode (`DJANGO_DEVELOPMENT=1`) uses `webapp/db.sqlite3`; production uses `/var/opt/babylon/db.sqlite3`.

```bash
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate --database dutch   # each dictionary's words have their own SQLite file
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate --database english
DJANGO_DEVELOPMENT=1 uv run python manage.py makemigrations
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver
DJANGO_DEVELOPMENT=1 uv run python manage.py test --parallel 4 herodotus lexicon library planner tasks training webapp   # tests live in each app's tests/ package; webapp/tests/ covers the project shell (Home, header, shared assets)

# Browser tests (Playwright/Chromium, skipped by default; one-time: uv run playwright install chromium; Herodotus's need its client built, see below)
BROWSER_TESTS=1 DJANGO_DEVELOPMENT=1 uv run python manage.py test --parallel 4 herodotus.test_browser lexicon.test_browser library.test_browser planner.test_browser tasks.test_browser training.test_browser webapp.test_browser   # BROWSER_HEADED=1 to watch (without --parallel)

DJANGO_DEVELOPMENT=1 uv run mypy . ../tools --config-file=../pyproject.toml   # clean (0 errors): keep it that way
uv run ruff check . && uv run ruff format --check .                    # lint + format (the only formatter; CI enforces both)

# Herodotus's page (not in git: build it once before opening /herodotus/ or running its browser tests), from clients/herodotus
npm ci && npm run build                                                # npm run watch while working on it; npm run check: types + unit tests

# Setup helpers
DJANGO_DEVELOPMENT=1 DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@example.com --username admin
DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token admin   # token for the GraphQL API and the MCP server
DJANGO_DEVELOPMENT=1 uv run python manage.py create_mcp_client            # OAuth client id/secret for the claude.ai connector
DJANGO_DEVELOPMENT=1 uv run python manage.py import_lexicon dutch   # download a dictionary's sources and build it (dutch ~1 min, english several)
DJANGO_DEVELOPMENT=1 uv run python manage.py run_worker                   # background tasks (--once for one round)
../scripts/dev-reset.sh   # delete the dev DB, migrate, create admin/admin
uv run python -m unittest discover -s tools -t .   # the tools' tests (from the repository root)
uv run python manage.py runserver 0.0.0.0:8921                           # production-like
```

## Project-wide architecture

- `webapp/` holds only the Django project and its tests (it is what the image ships); `clients/<app>/` the source of a page built with npm (only Herodotus has one; the image builds it). CI and automation code lives in `tools/` (standard library only, tests in `tools/tests/`), shell scripts run by hand in `scripts/`, the image's entrypoint in `docker/`.
- The project package `webapp/webapp/` holds what the apps share: the shell `templates/app_base.html` (Home at `/` has one link per app; the library's `base.html` and the planner's pages extend it; on a phone a house among the tabs replaces the title, and an app's page has no frame around it), `forms.py` (`BootstrapFormMixin`), `static/webapp/` (`css/site.css`, which also declares the fonts the planner and training share: "Babylon CM" for titles, "Babylon UI" (Inter) for text, in `fonts/`), `harness.py` (test bases), `http_client.py`, `feedback.py`, `access.py`, `background.py`. It belongs to the project and is tested in `webapp/tests/`.
- No app imports another: shared things are found by convention (`<app>/mcp/tools.py`, `<app>/tasks.py` `SCHEDULES`).
- The shell has a skip link, a labelled `<nav>` and `<main>`; a failed HTMX request is said by `static/webapp/js/request-errors.js` (the server's text when it is a short plain line). Browser tests check pages with `self.assert_accessible()` (axe-core, vendored by `scripts/vendor-js.sh`; serious and critical only; the library's main pages do).
- Authentication is required for every view except login (`LoginRequiredMiddleware`).
- Which apps an account opens (`webapp/access.py`, `can_open`): the library and the planner hold one person's data and need `library.open_library` / `planner.open_planner`, training `training.open_training` (each person seeing only their own), the dictionaries `lexicon.open_lexicon` (shared words, each person's saved words their own), and Herodotus `herodotus.open_herodotus` (one timeline, shared and edited by whoever opens it); superusers have every permission, grant others in `/admin/`. The permissions live on `Book`, `Series`, `Program`, `SavedWord` and Herodotus's `Event`'s `Meta`. Enforced by `AppAccessMiddleware` (403 by URL namespace), the GraphQL view, Herodotus's DRF permission class (DRF views skip both middlewares) and the MCP scopes a caller keeps.
- **Roles** are groups made by data migrations, described in each app's `access.py` (permission names as constants; never spell the strings); each app's CLAUDE.md lists its roles. Views use `@permission_required(..., raise_exception=True)`, templates hide controls with `perms.<app>.*`, tests are `<app>/tests/test_roles.py`.

## Graphs

Every app's graphs share one graphic code. The model is the lexicon's stats page (`lexicon/templates/lexicon/stats.html`, `lexicon.css` "stats"); a new graph, or one being changed, follows it whatever draws it (HTML, SVG or Vega: the library's settings are in `c-library-chart-theme.js`).

- **Colour says a role, never a category**: ink `#1a1a18` is what is counted; the accent `#a6381f` is the part that asks for attention (forgotten, unread, sold, a growing backlog); grey `#8a8a82` is what they are compared with. No fourth colour. A heat map goes from `#dedcd2` to ink. A graph with one series is ink only.
- **Numbers are written on the graph**: each bar has its number above it, and then there is no value axis and no grid. Only where there are too many marks to number (a bar a month, a line over years) are there a few hairlines (`#dedcd2`) with small muted labels. A line has its name and last value at its end.
- **Shapes are flat**: square corners, no gradient, shadow, frame or fill under a line; bars stand on a thin rule (`#6f6f68`), stacked parts are 1px of paper apart, and bars never touch.
- **Around it**: the title in Babylon CM over a thin rule; under the graph a note in small muted italics saying what is counted, which is also the only legend, with a small square of the colour before its words (no legend box). Labels are Inter, 11-12px.
- **Headline numbers** above graphs: a small muted label, the number large in bold Babylon CM, a small muted remark. No tiles or boxes.
- Nothing may depend on pointing or on colour alone: a tooltip only adds detail, and a screen reader gets the numbers. A graph fits a page 320px wide, with fewer labels rather than overlapping ones.

## Gotchas

- Settings come from env vars (table in README "Configuration"). Without `DJANGO_DEVELOPMENT=1` `DJANGO_SECRET_KEY` is required and `DEBUG` is off; CI runs `check --deploy` with a dummy production env, keep it warning-free.
- Frontend is Bootstrap 4 (the base section of `webapp/static/webapp/css/site.css`, the stylesheet every app shares), not 5: classes like `badge bg-secondary` do nothing. The base section is pruned to the classes templates use, so a valid Bootstrap 4 class that isn't used yet may need its rules restored.
- Dev static files have no cache headers; hard-refresh when a CSS change doesn't show. Production serves hashed files via WhiteNoise (`webapp/storage.py`, needs `collectstatic`); `/healthz` is answered by `HealthCheckMiddleware` before login/host checks.
- The Docker image (port 8000) runs `docker/entrypoint.sh`: chown the data dir, drop to a non-root user, migrate, note the release (`webapp/release.py`), worker, gunicorn. Changing the port or env vars needs a matching change in the runtipi-appstore repo (`apps/babylon`).
- SQLite runs in WAL with `transaction_mode: IMMEDIATE`; restore with `restore_database` / `check_database` (`library/services/database_backup.py`); back up with SQLite's `.backup`, never by copying the `.sqlite3` file alone (the `-wal` file holds recent writes). The app makes no backups itself; the background worker runs the clean-ups daily.
- Never hold `transaction.atomic()` across a network call (SQLite allows one writer): wrap only the DB writes, use `bulk_create`/`bulk_update` for multi-row writes, and page commands with a `pk__gt` cursor, not sliced offsets.
- Outbound HTTP goes through `webapp/http_client.get` / `post_json`, shared by every app (timeout, `raise_for_status`; GET retries, a POST never does); never call `requests.get` directly (`webapp/tests/test_http_client` greps every app for it).
- The feedback box (`webapp/feedback.py`, `templates/feedback/`, shown by the `feedback` context processor on the pages of the apps in `APPS` only; a new app joins `APPS` and gets its `app:<app>` label on GitHub) files a GitHub issue labelled `app:<app>`, the app taken from the posted page path, never from a client-sent label. Screenshots (`webapp/screenshots.py`, `js/feedback.js`) are redrawn without metadata and uploaded first with the undocumented call `gh --attach` makes; if one is refused no issue is filed. Off without `GITHUB_FEEDBACK_TOKEN`; a new env var needs the matching change in the runtipi-appstore repo.
- `ALLOWED_HOSTS` doesn't include `localhost`; use `127.0.0.1` (or `HTTP_HOST="127.0.0.1"` with the test client in `manage.py shell`).
- A `RemovedInDjango2028Warning` fails the test run (`webapp/test_runner.py`): fix what raises it, don't silence it. `.python-version`, `pyproject.toml` and the `Dockerfile` name one Python version (a test holds it). `openai` and `agents` are imported with `lazy` (keep it so; `PYTHON_LAZY_IMPORTS=all` breaks startup).
- Migrations are numbered per branch: after merging or pulling `main`, check for two `00NN` files with the same number and renumber yours (update its `dependencies`).

## Workflow

- Run the tests and mypy before calling work done; add tests under the app's `tests/` for behavior changes.
- Each app keeps its own tests (`<app>/tests/`), browser tests (`<app>/test_browser/`) and query budgets (`<app>/tests/test_query_budgets.py`, based on `QueryBudgetCase` in `webapp/harness.py`); nothing of one app lives in another. Query counts live only in `test_query_budgets`: each asserts a constant count as data grows plus a ceiling; don't add ad-hoc `assertNumQueries` elsewhere, and put new hot paths there.
- Browser tests: subclass `BrowserTestCase` (`webapp/harness.py`, `self.page` signed in by cookie, no page opened yet) with `@browser_test` in the app's `test_browser/` package; run them for UI/HTMX changes.
- mypy config is `[tool.mypy]` in `pyproject.toml` only. `check_untyped_defs` is global. Annotate every function outside migrations and tests; `disallow_untyped_defs` enforces it only for the modules listed in `[[tool.mypy.overrides]]`, so add new modules there. Avoid new `# type: ignore`; justify and comment the ones that remain.
- CI enforces a coverage floor (`fail_under` in `[tool.coverage.report]`; unit tests only): `uv run coverage run --rcfile=../pyproject.toml manage.py test --parallel 4 herodotus lexicon library planner tasks training webapp && uv run coverage combine --rcfile=../pyproject.toml && uv run coverage report --rcfile=../pyproject.toml`.
- The feedback loop (README; `.github/workflows/claude-*.yaml`, `tools/claude_loop/`): the job that runs Claude holds only a read-only token, only `publish` and the board's steps write, and only the owner's text reaches Claude; keep it so. Cards on the owner's board drive it too (`board.py`; columns and project number in `marks.py`): Actions has no event for a moved card, so `claude-board.yaml` polls. Reports posted with `BOT_TOKEN` carry a hidden mark so that they can't start another run.
- Releases: only the manual `Release` workflow (`gh workflow run release.yaml -f bump=auto`): bumps `pyproject.toml`, tags, creates the release and publishes the Docker image (`<version>` + `latest`). A PR with the label `release` starts it by itself once CI passes on `main` after the merge (`release-on-label.yaml`); other merges don't release. `main` requires the CI jobs `changes`, `checks`, `tests` and `docker` (ruleset "main needs CI"; rename them there too; a skipped job counts as passed, so `changes` has to be in it), so `gh pr merge --auto --squash` waits for CI; the release pushes its version commit past the rule with `BOT_TOKEN`.
- CI (`.github/workflows/ci.yaml`) is sized for Actions minutes (billed per job, rounded up to a minute): one `checks` job (lint, mypy, migration drift + `uv lock --check`, `check --deploy`, `pip-audit`), the tools' tests (in that job), then what `tools/affected_apps.py` (job `changes`) picks: an app's files → that app + the project's tests; browser tests only when its pages changed; Docker only when `DOCKER_INPUTS` changed; project package, migrations, `apps.py`, deps, CI → everything; `clients/<app>/` → that client's checks, its app and Docker; docs → nothing. PRs: checks, unit tests, Docker; no browser tests, so run them locally for page changes. Push to `main`: checks and browser tests of the pages the push changed (the release waits for them). Nightly: `pip-audit`, plus unit tests and Docker for what changed since the last nightly run that passed. `workflow_dispatch` runs everything. A new app is found by its `apps.py`; if the project package starts importing another app module, add it to `PROJECT_IMPORTS` (a test enforces it). Actions are pinned by SHA; Dependabot keeps them current.
- After a commit, a hook names the CLAUDE.md files and rules covering what it touched. Update them only for durable changes, and put a fact in the narrowest place that covers it: a docstring if it is about one module, `docs/` if it is what the app should do, and CLAUDE.md only for what holds between files. Keep each under 10 KB: take out what is said elsewhere before adding.
