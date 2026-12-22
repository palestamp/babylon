#!/bin/sh
# Reset the development database: delete webapp/db.sqlite3, migrate and create an admin/admin superuser.
# Only touches the dev DB; never the migrations or the production database.
set -eu
cd "$(dirname "$0")/../webapp"
export DJANGO_DEVELOPMENT=1
rm -f db.sqlite3
uv run python manage.py migrate
uv run python manage.py migrate --database dutch  # kept: the dutch.sqlite3 file is rebuilt only by import_lexicon
DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@example.com --username admin
