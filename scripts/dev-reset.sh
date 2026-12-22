#!/bin/sh
# Reset the development database: delete webapp/db.sqlite3, migrate and create an admin/admin superuser.
# Only touches the dev DB; never the migrations or the production database.
set -eu
cd "$(dirname "$0")/../webapp"
export DJANGO_DEVELOPMENT=1
rm -f db.sqlite3
uv run python manage.py migrate
# the dictionaries' words (dutch.sqlite3, english.sqlite3) are kept: only import_lexicon rebuilds them
uv run python manage.py migrate --database dutch
uv run python manage.py migrate --database english
DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@example.com --username admin
