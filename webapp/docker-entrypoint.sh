#!/bin/sh
set -e

# Bind-mounted data directories are usually owned by root: fix that, then drop privileges.
if [ "$(id -u)" = 0 ]; then
    chown babylon /var/opt/babylon
    exec setpriv --reuid=babylon --regid=babylon --init-groups "$0" "$@"
fi

python manage.py migrate --noinput

# Daily housekeeping (single replica per database): purge expired sessions and finished jobs.
# BACKUP_INTERVAL_HOURS=0 disables it.
if [ "${BACKUP_INTERVAL_HOURS:-24}" != "0" ]; then
    (
        while true; do
            python manage.py clearsessions || echo "clearsessions failed" >&2
            python manage.py purge_jobs || echo "purge_jobs failed" >&2
            python manage.py purge_planner || echo "purge_planner failed" >&2
            sleep "$(( ${BACKUP_INTERVAL_HOURS:-24} * 3600 ))"
        done
    ) &
fi

# Google Calendar import (planner): only when configured; GOOGLE_SYNC_INTERVAL_SECONDS=0 leaves "Sync now" only.
if [ -n "${GOOGLE_SERVICE_ACCOUNT_FILE:-}" ] && [ -n "${GOOGLE_CALENDAR_ID:-}" ] \
    && [ "${GOOGLE_SYNC_INTERVAL_SECONDS:-300}" != "0" ]; then
    (
        while true; do
            python manage.py sync_google_calendar >/dev/null || echo "sync_google_calendar failed" >&2
            sleep "${GOOGLE_SYNC_INTERVAL_SECONDS:-300}"
        done
    ) &
fi

exec gunicorn webapp.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-4}" \
    --no-control-socket \
    --access-logfile -
