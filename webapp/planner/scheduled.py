"""What the planner runs on a schedule (see `webapp/scheduled_tasks.py`)."""

from datetime import time

from django.tasks import task

from webapp.scheduled_tasks import ScheduledTask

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


SCHEDULED = (
    ScheduledTask(purge_planner, "Delete planner history older than the 'History kept' setting", daily_at=time(3)),
    ScheduledTask(sync_google_calendar, "Import the events you invited the planner to", every_minutes=5),
)
