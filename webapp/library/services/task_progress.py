"""What a person sees of a background task they started: its page polls `state_of`. How the task went is its Django task
result; `TaskProgress` adds whose it is, the messages it has written so far and an error meant for people.

A task started here takes the progress id first, works inside `reporting(id)` and returns `outcome(...)`."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.contrib.auth.models import AnonymousUser, User
from django.db import transaction
from django.tasks import Task, TaskResult, TaskResultStatus, default_task_backend
from django.tasks.exceptions import TaskResultDoesNotExist
from django.utils import timezone

from webapp.background import TaskInterrupted

from ..models import TaskProgress

KEPT = timedelta(days=1)
INTERRUPTED = "This was interrupted. Please try again."
FAILED = "Something went wrong. Please try again."


class UserFacingError(Exception):
    """Raised by a task to fail with a message that is safe to show the person who started it."""


class ProgressWriter:
    """Appends messages to the progress of a task (what its page shows)."""

    def __init__(self, progress_id: str) -> None:
        self.progress_id = progress_id
        self._messages: list[str] = []

    def write(self, message: str) -> None:
        self._messages.append(message)
        TaskProgress.objects.filter(pk=self.progress_id).update(messages=self._messages)


def start(user: User, task: Task[..., Any], *args: Any) -> TaskProgress:
    """Enqueue `task` for `user`; both are saved at once, so the worker never runs one without its progress."""
    with transaction.atomic():
        progress = TaskProgress(user=user)
        progress.result_id = task.enqueue(progress.pk, *args).id
        progress.save()
    return progress


@contextmanager
def reporting(progress_id: str) -> Iterator[ProgressWriter]:
    """Around the work of a task: what to write messages to; a `UserFacingError` is kept for the page."""
    try:
        yield ProgressWriter(progress_id)
    except UserFacingError as error:
        TaskProgress.objects.filter(pk=progress_id).update(error=str(error)[:500])
        raise


def outcome(redirect_url: str, warnings: list[str]) -> dict[str, Any]:
    """What a task returns: where its page goes next, and what to say there."""
    return {"redirect_url": redirect_url, "warnings": warnings}


@dataclass(frozen=True)
class State:
    """A started task as its page shows it."""

    progress: TaskProgress
    result: TaskResult[..., Any]

    @property
    def is_waiting(self) -> bool:
        return self.result.status == TaskResultStatus.READY

    @property
    def is_active(self) -> bool:
        return not self.result.is_finished

    @property
    def is_done(self) -> bool:
        return self.result.status == TaskResultStatus.SUCCESSFUL

    @property
    def redirect_url(self) -> str:
        return str(self.result.return_value["redirect_url"])

    @property
    def warnings(self) -> list[str]:
        return list(self.result.return_value["warnings"])

    @property
    def error(self) -> str:
        if self.result.status != TaskResultStatus.FAILED:
            return ""
        if self.progress.error:
            return self.progress.error
        interrupted = f"{TaskInterrupted.__module__}.{TaskInterrupted.__qualname__}"
        return INTERRUPTED if self.result.errors[-1].exception_class_path == interrupted else FAILED


def state_of(progress_id: str, user: User | AnonymousUser) -> State | None:
    """A task the user started; None if unknown, forgotten or someone else's."""
    if not isinstance(user, User):
        return None
    progress = TaskProgress.objects.filter(pk=progress_id, user=user).first()
    if progress is None:
        return None
    try:
        return State(progress, default_task_backend.get_result(progress.result_id))
    except TaskResultDoesNotExist:
        return None


def purge() -> int:
    """Forget the progress of tasks started over a day ago."""
    deleted, _ = TaskProgress.objects.filter(created_at__lt=timezone.now() - KEPT).delete()
    return deleted
