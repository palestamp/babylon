"""Enqueueing what is due. The worker calls `register` once and `enqueue_due` every now and then; "Run now" in the admin
is a plain `enqueue`."""

from datetime import datetime

from django.db import transaction
from django.tasks import TaskResult, TaskResultStatus
from django.tasks.exceptions import TaskResultDoesNotExist, TaskResultMismatch
from django.utils import timezone

from webapp.background import schedules

from .models import ScheduledTask


def register() -> None:
    """A row for every schedule in the code, with its first times; what you changed stays. Rows of tasks that are gone are
    deleted."""
    known = schedules()
    ScheduledTask.objects.exclude(name__in=known).delete()
    for name, schedule in known.items():
        ScheduledTask.objects.get_or_create(
            name=name, defaults={"every_minutes": schedule.every_minutes, "daily_at": schedule.daily_at}
        )


def last_result(row: ScheduledTask) -> TaskResult[..., object] | None:
    """How its last run went or goes; None when it never ran, or the result has been pruned."""
    schedule = schedules().get(row.name)
    if schedule is None or not row.last_result_id:
        return None
    try:
        return schedule.task.get_result(row.last_result_id)
    except TaskResultDoesNotExist, TaskResultMismatch, ImportError:  # (ImportError: the task has moved since)
        return None


def enqueue(row: ScheduledTask) -> bool:
    """Enqueue its task; False when the last run hasn't finished (or even begun) yet."""
    result = last_result(row)
    if result is not None and not result.is_finished:
        return False
    with transaction.atomic():
        result = schedules()[row.name].task.enqueue()
        row.last_enqueued_at, row.last_result_id = timezone.now(), result.id
        row.save(update_fields=["last_enqueued_at", "last_result_id"])
    return True


def enqueue_due(now: datetime) -> list[str]:
    """Enqueue every scheduled task that is due; returns their names."""
    return [row.name for row in ScheduledTask.objects.all() if row.is_due(now) and enqueue(row)]


def summary(result: TaskResult[..., object] | None) -> str:
    """A result in one line, for the admin."""
    if result is None:
        return "–"
    if result.status == TaskResultStatus.FAILED:
        lines = result.errors[-1].traceback.strip().splitlines() if result.errors else []
        return f"failed: {lines[-1] if lines else 'no details'}"
    if result.status == TaskResultStatus.SUCCESSFUL:
        return f"ok: {result.return_value}"
    return "running" if result.status == TaskResultStatus.RUNNING else "waiting for the worker"
