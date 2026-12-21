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
    if not google_sync.configured():
        return "Google Calendar is not configured."
    result = google_sync.sync()
    if result.error:
        raise GoogleError(result.error)
    return str(result)


SCHEDULES = (
    Schedule(purge_planner, "Delete planner history older than the 'History kept' setting", daily_at=time(3)),
    Schedule(sync_google_calendar, "Import the events you invited the planner to", every_minutes=5),
)
