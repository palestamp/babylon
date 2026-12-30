"""What a person sees of a background task they started: its page polls `state_of`. How the task went is its Django task
result; `TaskProgress` adds whose it is, the messages it has written so far and an error meant for people.

A task started here takes the progress id first, works inside `reporting(id, attempt)` and returns `outcome(...)`.
The same `key` started twice is one task; a failed one is run again only when asked to (`retry`)."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.contrib.auth.models import AnonymousUser, User
from django.db import transaction
from django.db.models import QuerySet
from django.tasks import Task, TaskResult, TaskResultStatus, default_task_backend
from django.tasks.exceptions import TaskResultDoesNotExist
from django.utils import timezone

from webapp.background import TaskInterrupted

from ..models import Book, TaskProgress

KEPT = timedelta(days=1)
INTERRUPTED = "This was interrupted. Please try again."
FAILED = "Something went wrong. Please try again."


class UserFacingError(Exception):
    """Raised by a task to fail with a message that is safe to show the person who started it."""


class Superseded(Exception):
    """A newer attempt has taken over this progress: what this one did must not be kept."""


class ProgressWriter:
    """What an attempt tells its progress: messages for the page, and the book once it is saved. An attempt that is
    no longer the latest changes nothing."""

    def __init__(self, progress_id: str, attempt: str | None = None) -> None:
        self.progress_id = progress_id
        self.attempt = attempt
        self._messages: list[str] = []

    def mine(self) -> QuerySet[TaskProgress]:
        rows = TaskProgress.objects.filter(pk=self.progress_id)
        return rows if self.attempt is None else rows.filter(result_id=self.attempt)

    def write(self, message: str) -> None:
        self._messages.append(message)
        self.mine().update(messages=self._messages)

    def saved_book(self) -> Book | None:
        """The book an earlier attempt got as far as saving."""
        return Book.objects.filter(pk__in=TaskProgress.objects.filter(pk=self.progress_id).values("book_id")).first()

    def saved(self, book: Book) -> None:
        """Call in the transaction that saves `book`."""
        if not self.mine().update(book=book) and TaskProgress.objects.filter(pk=self.progress_id).exists():
            raise Superseded


def start(user: User, task: Task[..., Any], *args: Any, key: str | None = None) -> TaskProgress:
    """Enqueue `task` for `user`; both are saved at once, so the worker never runs one without its progress."""
    with transaction.atomic():
        progress = TaskProgress.objects.filter(pk=key, user=user).first() if key else None
        if progress is None:
            progress = TaskProgress(user=user)
            if key:
                progress.pk = key
        elif not _is_gone(progress):
            return progress
        _enqueue(progress, task, *args)
    return progress


def started(user: User, key: str) -> bool:
    """Whether `start` with this key would only lead to the task that is there."""
    progress = TaskProgress.objects.filter(pk=key, user=user).first()
    return progress is not None and not _is_gone(progress)


def retry(progress: TaskProgress, task: Task[..., Any], *args: Any) -> None:
    """Run a failed task again; anything else is left as it is."""
    with transaction.atomic():
        progress.refresh_from_db()
        state = state_of(progress.pk, progress.user)
        if state is not None and state.error:
            _enqueue(progress, task, *args)


def _enqueue(progress: TaskProgress, task: Task[..., Any], *args: Any) -> None:
    progress.result_id = task.enqueue(progress.pk, *args).id
    progress.messages, progress.error = [], ""
    progress.save()


def _is_gone(progress: TaskProgress) -> bool:
    """Nothing to show for it any more: its result was forgotten, or the book it saved was deleted."""
    state = state_of(progress.pk, progress.user)
    return state is None or (state.is_done and progress.book_id is None)


@contextmanager
def reporting(progress_id: str, attempt: str | None = None) -> Iterator[ProgressWriter]:
    """Around the work of a task: what to write to; a `UserFacingError` is kept for the page."""
    writer = ProgressWriter(progress_id, attempt)
    try:
        yield writer
    except UserFacingError as error:
        writer.mine().update(error=str(error)[:500])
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
