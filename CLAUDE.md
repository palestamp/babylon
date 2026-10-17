# CLAUDE.md

Babylon is a Django personal library manager (books, reviews, market items) with a `library` app under `webapp/`.

## Commands

IMPORTANT: all manage.py commands MUST be called from `PROJECT_ROOT/webapp` directory.

```bash
# Development mode uses webapp/db.sqlite3 (production uses /var/opt/babylon/db.sqlite3)
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Create superuser
DJANGO_DEVELOPMENT=1 DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@gmail.com --username admin

# Generate API token for the books JSON API
DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token admin

# Database reinitialization (from webapp/ directory)
./reinit.sh

# Production-like server
uv run python manage.py runserver 0.0.0.0:8921

# Type checking (from webapp/ directory)
uv run mypy . --config-file=mypy.ini

# Tests (from webapp/ directory); mypy currently reports 23 pre-existing errors
DJANGO_DEVELOPMENT=1 uv run python manage.py test library
```

## Notes

- Authentication is required for all views except login (`LoginRequiredMiddleware`).
- Image processing (thumbnails, border color extraction) happens on model save.
- Load commands from `.claude/commands`.

## Domain model

- A book is **purchased** (`purchase_date` set), **owned** (purchased and not sold) or **sold** (`sale_date` + `sale_price`, in cents like `purchase_price`). These are defined once in `library/ownership.py` (`purchased_q` / `owned_q` / `sold_q`, optional relation prefix such as `"book__"`) and exposed as `Book.objects.purchased()/owned()/sold()`. Use them instead of writing `purchase_date__isnull` / `sale_date__isnull` filters by hand. `#own` and `#sold` in search use them too.
- Sold books stay in the library, dimmed, but leave the owned size, pages and unread value. They still count as read, and total spent is net of sale proceeds. A book leaves the unread backlog once: by its first read or by being sold unread, whichever is first (a same-day read counts as read).
- Book "events" (purchase, read, sold) are synthetic: `services/book_events.py` builds them from model fields and `partials/book_event.html` renders them. A new event type needs both.
- Stats for the graphs page live in `services/library_stats.py`; `library_cost_graph` in `views.py` only assembles the context.

## Gotchas

- Frontend is Bootstrap 4 (`static/library/css/sourcehut.css`), not 5: classes like `badge bg-secondary` do nothing. Put custom styles in `static/library/css/custom.css`.
- Static files are served with no cache headers, so browsers may keep an old `custom.css`; hard-refresh when a CSS change doesn't show.
- Saving a `Book` fetches images and generates an embedding (OpenAI). Without `OPENAI_API_KEY` the embedding error is only logged. In tests create books with `book.save(image_link_changed=False, generate_embedding=False)`.
- `ALLOWED_HOSTS` doesn't include `localhost`; use `127.0.0.1` (or `HTTP_HOST="127.0.0.1"` with the test client in `manage.py shell`).
- Migrations are numbered per branch: after merging or pulling `main`, check for two `00NN` files with the same number and renumber yours (update its `dependencies`).
- Releases: use the `new-release` command; the release notes list PRs since the last tag.
