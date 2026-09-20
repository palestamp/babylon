# CLAUDE.md

Babylon is a Django personal library manager (books, reviews, market items) with a `library` app and a `scraper` app under `webapp/`.

## Commands

IMPORTANT: all manage.py commands MUST be called from `PROJECT_ROOT/webapp` directory.

```bash
# Development mode uses webapp/db.sqlite3 (production uses /var/opt/babylon/db.sqlite3)
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Create superuser
DJANGO_DEVELOPMENT=1 DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@gmail.com --username admin

# Generate API token for scraper
DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token admin

# Database reinitialization (from webapp/ directory)
./reinit.sh

# Production-like server
uv run python manage.py runserver 0.0.0.0:8921

# Type checking (from webapp/ directory)
uv run mypy . --config-file=mypy.ini
```

## Notes

- Authentication is required for all views except login (`LoginRequiredMiddleware`).
- Image processing (thumbnails, border color extraction) happens on model save.
- Load commands from `.claude/commands`.
