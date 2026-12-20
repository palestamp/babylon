"""Housekeeping that belongs to no app in particular (see `webapp/scheduled_tasks.py`)."""

from datetime import time

from django.core.management import call_command
from django.tasks import task

from webapp.scheduled_tasks import ScheduledTask


@task
def clear_sessions() -> str:
    call_command("clearsessions")
    return "Deleted expired sessions."


SCHEDULED = (ScheduledTask(clear_sessions, "Delete expired login sessions", daily_at=time(3)),)
