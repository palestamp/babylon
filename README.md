

# Todo

## Library

* Page: lists of books (which acts as tags)
* AUX: make logging functionality clean in scraping modules
* AUX: organise complex queries
* AUX: fix re-saving images every time book is updated.
* AUX: integrate https://docs.astral.sh/ruff/ linter
* AUX: update https://blog.pecar.me/sqlite-django-config after Django 5.1
* AUX: use maintainable version of bootstrap

## Portfolio tracking

# API

Read-only GraphQL API at `POST /library/api/graphql/` (GraphiQL in dev mode). Authenticate with a token
(`DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token <user> [--expires-in-days N] [--revoke-existing]`; only a hash is stored) or a logged-in session (session POSTs need a CSRF token).
Queries are limited to depth 7, 15 aliases and 2000 tokens; list fields take `limit` (max 500) and `offset`;
introspection is only enabled in dev mode.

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
| `STATIC_ROOT` | `webapp/staticfiles` | Target of `collectstatic`; WhiteNoise serves it (hashed, compressed) when not in development |
| `PORT`, `GUNICORN_WORKERS`, `GUNICORN_THREADS` | `8000`, `2`, `4` | Docker image only: gunicorn port and concurrency |
| `DJANGO_LOG_LEVEL` | `INFO` | Root log level |
| `DJANGO_BEHIND_PROXY` | off | Trust `X-Forwarded-Proto` from a reverse proxy that sets it (needed for HTTPS redirect behind a TLS-terminating proxy) |
| `DJANGO_SECURE_SSL_REDIRECT`, `DJANGO_SESSION_COOKIE_SECURE`, `DJANGO_CSRF_COOKIE_SECURE` | on | Set to `0` to serve plain HTTP (e.g. on a LAN) |
| `DJANGO_SECURE_HSTS_SECONDS` | `31536000` | HSTS max-age (`0` disables) |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | on when HSTS is on | |
| `DJANGO_SECURE_HSTS_PRELOAD` | off | Deliberate opt-in; the preload check (W021) is silenced otherwise |
| `BABYLON_CONTACT_EMAIL` | empty | Contact address for the Open Library User-Agent |

`manage.py check --deploy` is clean with these set (CI verifies it). Docker example:

```bash
docker run -p 8921:8000 -v babylon-data:/var/opt/babylon \
  -e DJANGO_SECRET_KEY=... -e DJANGO_ALLOWED_HOSTS=library.example.com \
  -e DJANGO_CSRF_TRUSTED_ORIGINS=https://library.example.com -e DJANGO_BEHIND_PROXY=1 \
  babylon
```

The image runs gunicorn as the non-root user `babylon`; the entrypoint starts as root only to `chown` `/var/opt/babylon` (bind mounts are usually root-owned) and then drops privileges. Static files are collected
at build time and served by WhiteNoise. The entrypoint runs `migrate` and then starts gunicorn, so run a single
replica per database. `GET /healthz` (no login, any host, no HTTPS redirect) returns 200 when the database
answers; the image's `HEALTHCHECK` uses it.

The committed secret key of earlier versions is no longer used: any deployment must set a new `DJANGO_SECRET_KEY`
(existing sessions are invalidated once).

# Useful commands

