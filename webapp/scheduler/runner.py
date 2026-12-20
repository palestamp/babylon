"""Running what is due: `manage.py run_scheduler` calls `register` once and `tick` every `TICK_SECONDS`.

A job is a Django task (`django.tasks`) and is enqueued, not called. With the configured `ImmediateBackend` that runs it
right here, in the scheduler's own process, one after another. A backend with workers would return before the task has
run; `run` refuses that, since the outcome could not be recorded here.

There is one scheduler per database. A second one by accident does no harm: a run is claimed first (`_claim`)."""

import logging
from datetime import datetime, timedelta

from django.tasks import TaskResultStatus
from django.utils import timezone

from webapp.scheduled_tasks import scheduled_tasks

from .models import Heartbeat, ScheduledJob

logger = logging.getLogger(__name__)

TICK_SECONDS = 30
STOPPED_AFTER = timedelta(minutes=5)  # without a heartbeat for this long, the scheduler isn't running
OUTPUT_LENGTH = 2000
INTERRUPTED = "Interrupted: the scheduler stopped during this run."

Status = ScheduledJob.Status


def register() -> None:
    """A row for every task the code offers, with its first schedule; what you changed stays. Rows of tasks that are gone
    are deleted, and a run the last scheduler didn't finish has failed."""
    tasks = scheduled_tasks()
    ScheduledJob.objects.exclude(name__in=tasks).delete()
    for name, scheduled in tasks.items():
        ScheduledJob.objects.get_or_create(
            name=name, defaults={"every_minutes": scheduled.every_minutes, "daily_at": scheduled.daily_at}
        )
    ScheduledJob.objects.filter(last_status=Status.RUNNING).update(
        last_status=Status.FAILED, last_output=INTERRUPTED, last_finished=timezone.now()
    )


def tick() -> list[str]:
    """Run every job that is due; returns their names."""
    Heartbeat.objects.update_or_create(pk=1, defaults={"seen_at": timezone.now()})
    return [job.name for job in ScheduledJob.objects.all() if job.is_due(timezone.now()) and run(job)]


def run(job: ScheduledJob) -> bool:
    """Run a job and record how it went; False when another scheduler took it. A failing job never raises."""
    if not _claim(job, timezone.now()):
        return False
    try:
        result = scheduled_tasks()[job.name].task.enqueue()
        if not result.is_finished:
            raise RuntimeError("The scheduler needs a TASKS backend that runs a task at once (ImmediateBackend).")
        if result.status == TaskResultStatus.SUCCESSFUL:
            status, output = Status.OK, str(result.return_value or "")
        else:  # its last line says what went wrong; `django.tasks` has logged the whole traceback
            status, output = Status.FAILED, result.errors[-1].traceback.strip().splitlines()[-1]
    except Exception as error:
        logger.exception("Scheduled job %s could not be run", job.name)
        status, output = Status.FAILED, f"{type(error).__name__}: {error}"
    ScheduledJob.objects.filter(pk=job.pk).update(
        last_status=status, last_output=output[:OUTPUT_LENGTH], last_finished=timezone.now()
    )
    return True


def _claim(job: ScheduledJob, now: datetime) -> bool:
    """Mark the job as started, unless it was since we read it."""
    unchanged = ScheduledJob.objects.filter(pk=job.pk, last_started=job.last_started)
    return bool(
        unchanged.update(
            last_started=now, last_finished=None, last_status=Status.RUNNING, last_output="", run_requested_at=None
        )
    )


def stopped(now: datetime) -> str | None:
    """Why nothing will run, for the admin; None while the scheduler is running."""
    beat = Heartbeat.objects.first()
    if beat is None:
        return "The scheduler has never run."
    if beat.seen_at >= now - STOPPED_AFTER:
        return None
    return f"The scheduler was last seen at {timezone.localtime(beat.seen_at):%a %-d %b %H:%M}: nothing runs now."
