"""Housekeeping that belongs to no app in particular (see `webapp/background.py`)."""

from datetime import time, timedelta

from django.core.management import call_command
from django.tasks import task
from django.utils import timezone
from django_tasks_db.models import DBTaskResult

from webapp.background import Schedule

RESULTS_KEPT = timedelta(days=7)


@task
def clear_sessions() -> str:
    call_command("clearsessions")
    return "Deleted expired sessions."


@task
def prune_results() -> str:
    old = DBTaskResult.objects.finished().filter(finished_at__lt=timezone.now() - RESULTS_KEPT)
    return f"Deleted {old.delete()[0]} old task result(s)."


SCHEDULES = (
    Schedule(clear_sessions, "Delete expired login sessions", title="Delete expired logins", daily_at=time(3)),
    Schedule(
        prune_results,
        "Delete the results of tasks that finished over a week ago",
        title="Delete old task results",
        daily_at=time(3),
    ),
)
