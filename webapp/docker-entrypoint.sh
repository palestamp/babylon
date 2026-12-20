#!/bin/sh
set -e

# Bind-mounted data directories are usually owned by root: fix that, then drop privileges.
if [ "$(id -u)" = 0 ]; then
    chown babylon /var/opt/babylon
    exec setpriv --reuid=babylon --regid=babylon --init-groups "$0" "$@"
fi

python manage.py migrate --noinput

# Housekeeping and the Google Calendar sync, on the schedules in /admin/scheduler/ (one container per database).
# Started again if it ever stops.
(
    while true; do
        python manage.py run_scheduler || echo "run_scheduler stopped" >&2
        sleep 30
    done
) &

exec gunicorn webapp.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-4}" \
    --no-control-socket \
    --access-logfile -
