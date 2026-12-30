"""The one background process: it enqueues what is due and runs whatever is enqueued, one task at a time, by priority.

Running a task is `django_tasks_db`'s work (its `Worker`, which empties the queue and returns in batch mode); this adds the
schedules, the heartbeat and the recovery of tasks a stopped worker left behind. There is one worker per database."""

import logging
import time
from datetime import datetime, timedelta

from django.db import close_old_connections
from django.tasks import DEFAULT_TASK_BACKEND_ALIAS
from django.utils import timezone
from django.utils.crypto import get_random_string
from django_tasks_db.management.commands.db_worker import Worker
from django_tasks_db.models import DBTaskResult

from webapp.background import TaskInterrupted, title_of

from . import scheduling
from .display import when
from .models import Heartbeat

logger = logging.getLogger(__name__)

POLL_SECONDS = 1  # how soon an enqueued task starts
SCHEDULE_EVERY = timedelta(seconds=30)  # how often the schedules are looked at
STOPPED_AFTER = timedelta(minutes=10)  # no heartbeat for this long (a long task holds it up): the worker isn't running


def new_worker() -> Worker:
    return Worker(
        queue_names=["*"],
        excluded_queue_names=[],
        interval=POLL_SECONDS,
        batch=True,
        backend_name=DEFAULT_TASK_BACKEND_ALIAS,
        startup_delay=False,
        max_tasks=None,
        worker_id=get_random_string(32),
    )


def run_forever() -> None:
    """Until SIGTERM or SIGINT: then the running task is finished first (a second signal ends it at once)."""
    worker = new_worker()
    worker.configure_signals()
    scheduling.register()
    fail_interrupted()
    logger.info("Worker started")
    looked: datetime | None = None
    while worker.running:
        try:
            now = timezone.now()
            if looked is None or now - looked >= SCHEDULE_EVERY:
                looked = now
                look_at_schedules(now)
            worker.run()
        except Exception:  # such as a locked database: the next round tries again
            logger.exception("Worker round failed")
        close_old_connections()
        if worker.running:
            time.sleep(POLL_SECONDS)


def run_once() -> list[str]:
    """Enqueue what is due, run everything that waits, and return the names of what was due."""
    scheduling.register()
    due = look_at_schedules(timezone.now())
    new_worker().run()
    return due


def look_at_schedules(now: datetime) -> list[str]:
    Heartbeat.objects.update_or_create(pk=1, defaults={"seen_at": now})
    return scheduling.enqueue_due(now)


def fail_interrupted() -> None:
    """A task still running when the worker starts was cut off by the end of the last one."""
    for result in DBTaskResult.objects.running():
        logger.warning("Task %s was interrupted", result.task_path)
        result.set_failed(TaskInterrupted("The worker stopped while this was running."))


def stopped(now: datetime) -> str | None:
    """Why nothing will run, for the admin; None while the worker is running."""
    beat = Heartbeat.objects.first()
    if beat is None:
        return "The worker has never run: start it with manage.py run_worker."
    if beat.seen_at >= now - STOPPED_AFTER:
        return None
    seen = f"The worker was last seen at {when(beat.seen_at)}"
    running = DBTaskResult.objects.running().first()
    if running is None:
        return f"{seen}: nothing runs now."
    # the heartbeat waits for the task, so a long one looks like this too
    return f"{seen}. “{title_of(running.task_name)}” is marked as running: the worker may only be busy with it."
