"""Enqueueing what is due. The worker calls `register` once and `enqueue_due` every now and then; "Run now" in the admin
is a plain `enqueue`."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from django.core.exceptions import SuspiciousOperation
from django.db import transaction
from django.tasks import TaskResult, TaskResultStatus
from django.tasks.exceptions import TaskResultDoesNotExist, TaskResultMismatch
from django.utils import timezone
from django_tasks_db.models import DBTaskResult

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


def last_results(rows: Iterable[ScheduledTask]) -> dict[int, TaskResult[..., object] | None]:
    """`last_result` of many rows in one query, by their pk."""
    rows = list(rows)
    stored = DBTaskResult.objects.in_bulk([pk for row in rows if (pk := _uuid(row.last_result_id))])
    found: dict[int, TaskResult[..., object] | None] = {}
    for row in rows:
        schedule, run = schedules().get(row.name), stored.get(_uuid(row.last_result_id))
        result = None
        if schedule is not None and run is not None:
            try:
                result = run.task_result
                if result.task.func != schedule.task.func:  # what `get_result` calls a mismatch
                    result = None
            except ImportError, SuspiciousOperation:  # the task has moved since
                result = None
        found[row.pk] = result
    return found


def _uuid(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None


def enqueue(row: ScheduledTask, due_at: datetime | None = None) -> bool:
    """Enqueue its task; False when the last run hasn't finished (or even begun) yet, or, given `due_at`, when it
    isn't due then. Both are judged on the row as it is inside the transaction (SQLite's are IMMEDIATE), so two
    callers can't both enqueue."""
    with transaction.atomic():
        fresh = ScheduledTask.objects.filter(pk=row.pk).first()
        if fresh is None or (due_at is not None and not fresh.is_due(due_at)):
            return False
        result = last_result(fresh)
        if result is not None and not result.is_finished:
            return False
        result = schedules()[fresh.name].task.enqueue()
        row.last_enqueued_at, row.last_result_id = timezone.now(), result.id
        row.save(update_fields=["last_enqueued_at", "last_result_id"])
    return True


def enqueue_due(now: datetime) -> list[str]:
    """Enqueue every scheduled task that is due; returns their names."""
    # the first check keeps the write lock for the ones that look due
    return [row.name for row in ScheduledTask.objects.all() if row.is_due(now) and enqueue(row, due_at=now)]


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
