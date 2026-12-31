#!/bin/sh
set -e

# Bind-mounted data directories are usually owned by root: fix that, then drop privileges.
if [ "$(id -u)" = 0 ]; then
    chown babylon /var/opt/babylon
    exec setpriv --reuid=babylon --regid=babylon --init-groups "$0" "$@"
fi

python manage.py migrate --noinput
# Each dictionary's words have a database of their own (rebuilt by `manage.py import_lexicon`)
python manage.py migrate --database dutch --noinput
python manage.py migrate --database english --noinput
# When this version first started here, for the admin's overview; not worth failing the start over
python -m webapp.release || echo "the release could not be noted" >&2

# The background worker: tasks enqueued by pages, and the scheduled ones (/admin/tasks/). One per database; started
# again if it ever stops.
(
    while true; do
        python manage.py run_worker || echo "run_worker stopped" >&2
        sleep 10
    done
) &

exec gunicorn webapp.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-4}" \
    --no-control-socket \
    --access-logfile -
