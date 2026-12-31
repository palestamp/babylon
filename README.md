

# Todo

## Library

* Page: lists of books (which acts as tags)
* AUX: make logging functionality clean in scraping modules
* AUX: organise complex queries
* AUX: use maintainable version of bootstrap

## Portfolio tracking

# Accounts

Owners (superusers) open everything, and only they open `/admin/`: people and their roles, API tokens, connected apps,
schedules and task runs. Other accounts get an app, or a role in it, as a role there:

- **Library visitor**: browses the catalogue (books, covers, works, search). No reviews, lists, read state or stats.
- **Library tenant**: adds and edits books and works but deletes neither; keeps her own reviews, read works and lists,
  and sees her own reading stats (not the library's cost and count stats).
- **Training tenant**: her own programs and sessions; adds exercises, but never changes or removes a shared one.

Reviews, read works and lists are each person's own, the owner's included. Planner access is the
`planner.open_planner` permission, under "Single permissions" of a person, and Herodotus's is
`herodotus.open_herodotus`: its timeline is one for everybody, so whoever opens it can also change and delete events.

# API

Read-only GraphQL API at `POST /library/api/graphql/` (GraphiQL in dev mode). Authenticate with a token
(`DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token <user> [--purpose "backup script"] [--expires-in-days N] [--revoke-existing]`; only a hash is stored) or a logged-in session (session POSTs need a CSRF token).
Queries are limited to depth 7, 15 aliases and 2000 tokens; list fields take `limit` (max 500) and `offset`;
introspection is only enabled in dev mode. The API needs the `library.use_library_api` permission (superusers have it),
and its reviews, lists and read state are the caller's own.

```bash
curl -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"query": "{ books(owned: true, limit: 5) { title author averageRating reviews { rating dateRead } lists { slug } } }"}' \
  http://127.0.0.1:8000/library/api/graphql/
```

More queries:

```graphql
{ books(search: "#own @fiction") { id title isOwned isSold isRead } }
{ book(id: 1) { title works { title numberOfPages } recommendations { similarityScore recommendedBook { title } } } }
{ lists { name slug } }
{ list(slug: "favourites") { name books { title } } }
{ reviews(bookId: 1) { rating review dateRead } }
```

## MCP server (Claude connector)

`POST /library/mcp` is a read-only [MCP](https://modelcontextprotocol.io) server, so Claude (claude.ai on the web,
desktop and mobile, scheduled tasks) can answer from the library itself. Tools: `library_snapshot` (books and works
as compact rows with an explicit ownership state: `owned`, `given away`, `read-not-owned`, `wanted`), `find` and
`check_many` (fuzzy author/title lookup across Cyrillic and Latin, diacritics and word order), `reading_history`
and a read-only `graphql_query`. It never ranks or recommends; Claude does the judging. Planner tools read and change the plan;
training tools (`training_*`) read your programs and the exercise catalogue and build your own programs and workouts
(scopes `training:read`/`training:write`; each person only ever sees and changes their own plan, and the shared
catalogue is only added to, by accounts allowed to add exercises).

Connect it in claude.ai (Settings → Connectors → Add custom connector):

1. On the server, register the client once: `uv run python manage.py create_mcp_client` (prints a client id and a
   secret, shown once). `--redirect-uri` replaces the default claude.ai callbacks.
2. Server URL `https://<your-host>/library/mcp`; under Advanced settings enter the client id and secret.
3. Connecting sends you to the normal Babylon login, then a consent screen for the `library:read` scope.

OAuth is django-oauth-toolkit (authorization code with PKCE S256, access tokens last an hour, refresh tokens 90 days);
discovery documents are at `/.well-known/oauth-protected-resource/library/mcp` and
`/.well-known/oauth-authorization-server`. For scripts and Claude Code, `Authorization: Token <key>` from
`generate_api_token` also works (read-only). Browser sessions are not accepted. Only the handshake-based protocol
versions (2025-03-26 to 2025-11-25) are spoken.

# Configuration

Settings come from environment variables. With `DJANGO_DEVELOPMENT=1` (local development) everything has a
default: `DEBUG` on, a throwaway secret key, `DB` at `webapp/db.sqlite3`, no HTTPS hardening. Without it
(production) `DJANGO_SECRET_KEY` is required, the app refuses to start without it.

| Variable | Default (production) | Meaning |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | required | Secret key; generate with `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `DJANGO_ALLOWED_HOSTS` | empty | Comma-separated host names |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | Comma-separated origins, e.g. `https://library.example.com` |
| `DJANGO_DEBUG` | off (on with `DJANGO_DEVELOPMENT=1`) | Debug mode |
| `DATABASE_PATH` | `/var/opt/babylon/db.sqlite3` | SQLite file |
| `DUTCH_DATABASE_PATH` | `dutch.sqlite3` beside `DATABASE_PATH` | The Dutch dictionary's words: a SQLite file of its own, rebuilt by `manage.py import_lexicon dutch` (no backup needed) |
| `ENGLISH_DATABASE_PATH` | `english.sqlite3` beside `DATABASE_PATH` | The English dictionary's words, likewise rebuilt by `manage.py import_lexicon english` (about 800 MB, and as much again while importing) |
| `LEXICON_SOURCES_DIR` | `lexicon-sources/` beside `DATABASE_PATH` | Where `import_lexicon` keeps its downloads (about 500 MB for Dutch, 600 MB more for English); put the GiGaNT-Molex zip here to use it. A `dutch-sources/` left beside it by an earlier version is renamed to it on the first import |
| `STATIC_ROOT` | `webapp/staticfiles` | Target of `collectstatic`; WhiteNoise serves it (hashed, compressed) when not in development |
| `PORT`, `GUNICORN_WORKERS`, `GUNICORN_THREADS` | `8000`, `2`, `4` | Docker image only: gunicorn port and concurrency |
| `DJANGO_LOG_LEVEL` | `INFO` | Root log level |
| `DJANGO_BEHIND_PROXY` | off | Trust `X-Forwarded-Proto` from a reverse proxy that sets it (needed for HTTPS redirect behind a TLS-terminating proxy) |
| `DJANGO_SECURE_SSL_REDIRECT`, `DJANGO_SESSION_COOKIE_SECURE`, `DJANGO_CSRF_COOKIE_SECURE` | on | Set to `0` to serve plain HTTP (e.g. on a LAN) |
| `DJANGO_SECURE_HSTS_SECONDS` | `31536000` | HSTS max-age (`0` disables) |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | on when HSTS is on | |
| `DJANGO_SECURE_HSTS_PRELOAD` | off | Deliberate opt-in; the preload check (W021) is silenced otherwise |
| `BABYLON_CONTACT_EMAIL` | empty | Contact address for the Open Library User-Agent |
| `GITHUB_FEEDBACK_TOKEN`, `GITHUB_FEEDBACK_REPO` | empty, `palestamp/babylon` | Turns on the feedback box in the corner of library, planner, training, Lexicon and Herodotus pages: a message becomes an issue in that repository, labelled `app:library`, `app:planner`, `app:training`, `app:lexicon` or `app:herodotus`. The token is a fine-grained personal access token limited to the repository with "Issues: read and write"; without it the box is not shown. Screenshots pasted, dropped or chosen in the box go into the issue; if GitHub refuses them (the log says so), give the token "Contents: read and write" too |
| `GOOGLE_TRANSLATE_API_KEY` | empty | Google Cloud Translation key: the dictionary offers "translate with Google" on a word the open sources leave untranslated; without it the button is not shown |
| `OPENAI_API_KEY` | empty | Enables the AI features (embeddings and recommendations, description improvement, works lookup); without it they are off and everything else works |
| `OPENAI_BASE_URL`, `OPENAI_TIMEOUT`, `OPENAI_MAX_RETRIES` | empty, `30`, `2` | OpenAI-compatible endpoint, request timeout in seconds, client retries |
| `AI_MEAL_MODEL` | `gpt-6.1-terra` | Vision model for Training food estimates (Responses API with structured outputs). Set on the worker independently of `AI_CHAT_MODEL`. |
| `AI_MEAL_DAILY_LIMIT` | `20` | Food estimates each person may ask for in a day, repeated ones included |
| `AI_MEAL_INPUT_PRICE`, `AI_MEAL_OUTPUT_PRICE` | `1`, `5` | US dollars per million input and output tokens of `AI_MEAL_MODEL`, for the spending shown in the admin. Change them with the model. |
| `AI_MEAL_SPEECH_MODEL`, `AI_MEAL_SPEECH_PRICE` | `gpt-transcribe`, `0.0045` | Speech model that turns a recording from the "log food" shortcut into the meal's note (OpenAI's transcription endpoint), and its price in US dollars per minute, for the spending shown in the admin (a model billed by tokens shows an unknown cost) |
| `AI_EMBEDDING_MODEL`, `AI_EMBEDDING_BATCH_SIZE`, `AI_CHAT_MODEL`, `WORKS_RESEARCH_MODEL` | `text-embedding-3-large`, `100`, `gpt-4o-mini`, `gpt-6-luna` | Models and books per embeddings request |
| `AI_SEARCH_LIMIT`, `AI_SEARCH_MARGIN` | `40`, `0.15` | `#about:` search: most books returned, and how far (cosine) below the best match a book may score |
| `PLANNER_MAX_BLOCK_MINUTES`, `PLANNER_MAX_DAILY_MINUTES`, `PLANNER_REST_MINUTES_PER_HOUR` | `120`, `300`, `15` | Planner defaults (editable on the planner's settings page, where a stored value wins), for series marked "draining": the longest single block and the most chain work per day (0 turns either limit off), and the rest earned per hour of a block before the next draining one (a long fixed event such as Work counts as at most one full block) |
| `GOOGLE_SERVICE_ACCOUNT_FILE`, `GOOGLE_CALENDAR_ID` | empty | Planner: import the Google Calendar events you invite `GOOGLE_CALENDAR_ID` (a Google account, e.g. a spare Gmail address) to, as read-only events. The file is a service account's JSON key; share that calendar with the service account's address ("See all event details"). Off unless both are set; see "Google Calendar" below |
| `GOOGLE_WORK_CALENDAR_ID` | empty | Planner: plan around the time this calendar (its address, usually a work email) is busy. Share it with the same service account as "See only free/busy (hide details)", which gives no titles or guests. Needs `GOOGLE_SERVICE_ACCOUNT_FILE`, not `GOOGLE_CALENDAR_ID`; see "Work calendar" below |
| `READING_BUDGET_START`, `READING_BUDGET_CENTS_PER_PAGE`, `READING_BUDGET_INITIAL`, `READING_BUDGET_SEED` | off, `3`, `0`, `DJANGO_SECRET_KEY` | Reading budget on the stats page: set a start date (`YYYY-MM-DD`) to turn it on; cents earned per page read (on average), starting balance in cents, and the secret seed of the random draws |

`manage.py check --deploy` is clean with these set (CI verifies it). Docker example:

```bash
docker run -p 8921:8000 -v babylon-data:/var/opt/babylon \
  -e DJANGO_SECRET_KEY=... -e DJANGO_ALLOWED_HOSTS=library.example.com \
  -e DJANGO_CSRF_TRUSTED_ORIGINS=https://library.example.com -e DJANGO_BEHIND_PROXY=1 \
  babylon
```

The image runs gunicorn as the non-root user `babylon`; the entrypoint starts as root only to `chown` `/var/opt/babylon` (bind mounts are usually root-owned) and then drops privileges. Static files are collected
at build time and served by WhiteNoise. The entrypoint runs `migrate` and then starts gunicorn, so run a single
replica per database. It also notes when a new version first starts, in `release.json` beside the database: the admin's
overview shows the version and how long ago it was deployed. `GET /healthz` (no login, any host, no HTTPS redirect) returns 200 when the database
answers; the image's `HEALTHCHECK` uses it.

## Google Calendar (planner)

Invite a dedicated Google account (e.g. a spare Gmail address) to the events the planner should plan around; it
imports them as read-only events (all-day events, and events that account organizes itself, are left out). Once:

1. In that account's Google Calendar settings, set "Add invitations to my calendar" to "Only if the sender is
   known" and add your own addresses to its Google Contacts.
2. In a Google Cloud project, enable the Google Calendar API, create a service account (no roles) and a JSON key.
3. Share the account's calendar with the service account's `…@….iam.gserviceaccount.com` address, with
   "See all event details".
4. Put the key in the data directory and set `GOOGLE_SERVICE_ACCOUNT_FILE` (its path) and `GOOGLE_CALENDAR_ID`
   (the account's address). The planner settings page shows the sync's state and has "Sync now";
   `manage.py sync_google_calendar` runs one sync.

### Work calendar

A calendar you can't invite the planner from, such as the one of your employer, can be planned around by when it is busy:

1. Share it with the service account's address (step 2 and 3 above; the settings page shows it) as "See only free/busy
   (hide details)". Nothing needs a sign-in with that account, and the same key keeps working.
2. Set `GOOGLE_WORK_CALENDAR_ID` to its address and press "sync now" on the planner's settings page.
3. Pick the label that covers your working hours there, and remove an event of your own that blocks the whole working day,
   or it keeps covering the gaps.

It is read every 5 minutes, a year ahead. The week shows its meetings one by one, with a link to each in Google Calendar.
They are read-only, and chains use the gaps between them; whole-day
entries take the whole day, evening included. A meeting you also invited the planner to is counted once. For a day off,
skip that day's time of the working-hours label in the week: nothing of the work calendar counts that day, also what is
added later, until you restore it (meetings you invited the planner to stay). When the calendar
can't be read, the week, the settings and the assistant's answers say so; the plan goes by the last good read for an hour,
and then all your working hours are taken (Monday to Friday, 08:00-18:00 when you picked no label) until a read works.

#### What the meetings are called

Google doesn't tell Babylon the titles of a calendar shared as free/busy. A Mac that has that calendar in Apple Calendar
(your work laptop) can: a small app there, "Babylon Calendar", sends the titles and locations of your meetings from
yesterday to two weeks ahead. It leaves out descriptions, guests and web links. The only events it changes are those of the
projects you sync (below).

1. On the laptop, add the account in System Settings, Internet Accounts, with calendars on (macOS 14 or newer).
2. On the planner's settings page press "connect a work laptop", and paste the command it shows into Terminal on the laptop.
   It holds the laptop's own key, which can do nothing but send titles and sync your projects; it is shown once.
3. Click Allow when macOS asks for access to your calendars. (macOS can't limit that to one calendar; the app reads only the
   one of `GOOGLE_WORK_CALENDAR_ID`.)

The app runs every 10 seconds while the laptop is awake; opening it from `~/Applications` runs it at once. The settings page
says when it was last heard and what went wrong; on the laptop that is in
`~/Library/Application Support/Babylon Calendar/last-run.txt`. It never updates itself: when the page says there is a newer
version, press "set up again". The assistant sees only that you are busy, unless you allow it to read the titles there.

Apple Calendar gets changes from Google when it wants to, and while it is closed maybe not at all. So the app presses View,
Refresh Calendars there every 5 minutes, or every minute while a change waits for it, and opens Calendar hidden when it is
closed. For that macOS asks you to allow control of System Events, and Accessibility, which would let the app control any
other one: there is nothing smaller. It needs the menus to be in English. Without it all else works: press Cmd+R in Apple
Calendar when something is missing.

"Disconnect and delete titles" ends the key and forgets everything the app sent. To take the app off the laptop, run
`bash ~/Library/Application\ Support/Babylon\ Calendar/remove.sh` there. The events of your projects stay in the calendar:
to have them deleted, first untick "Sync to work calendar" and wait until the week says nothing is left to do.

#### Projects in the work calendar

Tick "Sync to work calendar" on a project, and the app puts its planned work of the next two weeks in your work calendar:
an ordinary event per block, named like the project, with the step in its description. Then both sides follow each other:

| What you do | What happens |
|---|---|
| Move or resize an event in Google | Babylon does the same and pins it, within 5 minutes, also with the laptop closed. You can undo it. |
| Move work in Babylon, or it is planned anew | The event moves, once the laptop is awake |
| Move it on both sides | The later one by hand wins; a change by hand beats the planner's own |
| Delete the event | Babylon keeps that time free and plans the work elsewhere (once Apple Calendar on the laptop has been refreshed) |
| Move it where it can't be, such as before an earlier step | The event moves back, and the week says why |

A block that isn't in the work calendar yet has a ↻ in the week, and a line above the week says how many there are and what
they wait for.

## Database, backups and restore

SQLite runs in WAL mode with `synchronous=NORMAL`, a 5 s busy timeout and `BEGIN IMMEDIATE` transactions
(see `DATABASES` in `settings.py`), so concurrent requests queue instead of failing with "database is locked".

Slow work (looking up a new book), housekeeping and the Google Calendar sync are background tasks (Django's Tasks
framework, kept in the database). `manage.py run_worker` runs them; the Docker image starts it next to the web server.
**In development run it too, in a second terminal**, or a new book waits forever (`--once` runs what is due or waiting
and stops). `/admin/tasks/` shows when each scheduled task runs and how it went, and lets you change its schedule, turn
it off or run it now; every run is listed under "Tasks Database Backend".

The app does not back up the database itself: back up the volume from the host (rsync, restic, ...), e.g. with
`sqlite3 db.sqlite3 ".backup 'copy.sqlite3'"`, which is safe while the app runs. Without Docker, keep `python manage.py run_worker` running as
a service. By hand:

```bash
python manage.py clearsessions
python manage.py purge_planner
python manage.py check_database [FILE]      # PRAGMA integrity_check + foreign_key_check
```

To restore, stop the app, then run (a fresh container works too, mounting the volume and the backup):

```bash
python manage.py restore_database /path/to/backup.sqlite3 --yes
python manage.py check_database
```

The backup is verified first; the replaced database is kept as `db.sqlite3.before-restore`.

The committed secret key of earlier versions is no longer used: any deployment must set a new `DJANGO_SECRET_KEY`
(existing sessions are invalidated once).

## Moving Herodotus's data over (once)

Herodotus used to be an app of its own. `import_herodotus` copies its events, canvases and saved searches as they are,
ids and times included. It only reads the old file, and it copies everything or nothing.

1. Update the old app to its latest version and start it once (that converts old event types), then make a copy of its
   database with SQLite's `.backup`: `sqlite3 db.sqlite3 ".backup herodotus.sqlite3"`. From here on, don't edit
   anything in the old app.
2. Back up Babylon's database (above), put the copy in Babylon's data directory and run
   `python manage.py import_herodotus /var/opt/babylon/herodotus.sqlite3` in the container. It prints how many rows of
   each kind it copied. If Herodotus was already opened here, an empty "Default Canvas" exists and the command stops:
   `--replace` deletes what Herodotus holds here first.
3. Compare the timeline with the old app's, then delete the copy and retire the old app.

# Useful commands

```bash
# Lint and format (ruff; config in pyproject.toml). One-time: uv run pre-commit install
cd webapp
uv run ruff check . && uv run ruff format --check .
uv run ruff check --fix . && uv run ruff format .
```

## The feedback loop

Feedback from the app becomes a pull request with screenshots; the owner's part is to label it and to merge it. Only
the repository owner's issues and comments reach Claude, and only the owner can start it.

1. A new issue (the feedback box files one) gets a comment from Claude: what it understood, where that is in the code,
   how it would do it and what it needs to know. `@claude …` in a comment asks again (`claude-triage.yaml`).
2. Label the issue `claude`, or `claude-opus` for a hard one. Claude implements it, takes before and after pictures
   with made-up data, and opens a pull request labelled `release` (`claude-work.yaml`). It is a draft when lint, types,
   migrations or the tests (browser tests included) fail, or when only part is done. A question instead of a change
   adds `claude-blocked`: answer, then add `claude` again.
3. `@claude …` in a comment on the pull request revises it (a comment, not a review).
4. Merge. CI, the release and the image follow, and the Raspberry Pi updates itself
   (`home-server-deployments`), then comments "Deployed" on the pull request.

Each run uses the owner's Claude subscription. It needs two repository secrets: `CLAUDE_CODE_OAUTH_TOKEN`, from
`claude setup-token` (lasts a year), and `BOT_TOKEN`, a fine-grained token of the owner for this repository with
"Contents" and "Pull requests" read and write (GitHub refuses uploads from a workflow's own token; the job that runs
Claude never sees it). The labels `claude`, `claude-opus` and `claude-blocked` must exist.

## Releasing

Put the label `release` on a PR to release it: after the merge, once CI passes on `main`, the `Release` workflow starts
by itself, with everything merged since the last release. Other merges do not release; run the workflow yourself then
(Actions tab, or `gh workflow run release.yaml -f bump=auto`) from `main` once CI is green. It derives the next
version from the last tag (`auto`: breaking `!` commits bump major, `feat` bumps minor, anything else
patch), commits the new `version` to `pyproject.toml`, tags that commit, creates the GitHub release and
publishes `palestamp/babylon:<version>` and `:latest`.

`main` only takes commits on which the CI jobs `changes`, `checks`, `tests` and `docker` passed or had nothing to do (the
ruleset "main needs CI", Settings → Rules), so a pull request can be left to merge by itself: `gh pr merge --auto --squash`. Only the owner may go past the rule; the
release does, for its version commit, with `BOT_TOKEN` (see above): when that token has expired, releases fail at the push.
