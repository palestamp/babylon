"""What the library runs on a schedule (see `webapp/scheduled_tasks.py`)."""

from datetime import time

from django.tasks import task

from webapp.scheduled_tasks import ScheduledTask

from .services import jobs


@task
def purge_jobs() -> str:
    return f"Deleted {jobs.purge_jobs()} job(s)."


SCHEDULED = (ScheduledTask(purge_jobs, "Fail interrupted background jobs and delete finished ones", daily_at=time(3)),)
