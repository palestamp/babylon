"""The planner's background tasks (see `webapp/background.py`)."""

from datetime import time

from django.tasks import task

from webapp.background import Schedule

from .google.client import GoogleError
from .services import google_sync, retention


@task
def purge_planner() -> str:
    return str(retention.purge())


@task
def sync_google_calendar() -> str:
    results = google_sync.sync_all()
    results.sort(key=lambda result: not result.error)  # the failure first: the admin cuts a long line
    said = " ".join(map(str, results)) or "Google Calendar is not configured."
    if any(result.error for result in results):
        raise GoogleError(said)
    return said


SCHEDULES = (
    Schedule(
        purge_planner,
        "Delete planner history older than the 'History kept' setting, and synced events that ended over a week ago",
        title="Delete old planner history",
        daily_at=time(3),
    ),
    Schedule(
        sync_google_calendar,
        "Import the events you invited the planner to, and read when your work calendar is busy",
        title="Sync Google Calendar",
        every_minutes=5,
    ),
)
