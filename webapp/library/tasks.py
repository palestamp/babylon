"""The library's background tasks (see `webapp/background.py`)."""

from datetime import time
from typing import Any

from django.tasks import TaskContext, task
from django.urls import reverse

from webapp.background import Schedule

from .forms import NewBookForm
from .services import task_progress
from .services.book_creation import CreationOptions, create_book

SOMEBODY_WAITS = 10  # the priority of a task with a page open on it: before the scheduled ones


@task(priority=SOMEBODY_WAITS, takes_context=True)
def add_book(
    context: TaskContext[..., Any], progress_id: str, submitted: dict[str, str], reader: int | None
) -> dict[str, Any]:
    """Create the book of a submitted `NewBookForm` (its fields as posted), with everything looked up for it."""
    with task_progress.reporting(progress_id, context.task_result.id) as progress:
        form = NewBookForm(submitted)
        if not form.is_valid():  # the view checked it: only a deploy in between can change that
            raise task_progress.UserFacingError("The form is no longer valid. Please fill it in again.")
        options = CreationOptions(
            collect_missing_attributes=form.can_collect_missing_attributes(),
            improve_description=form.can_improve_description(),
            collect_works=form.can_collect_works(),
            another_copy=form.cleaned_data["another_copy"],
        )
        result = create_book(form.cleaned_data, options, progress, reader)
        return task_progress.outcome(reverse("library:book_detail", args=(result.book.pk,)), result.warnings)


@task
def purge_task_progress() -> str:
    return f"Deleted the progress of {task_progress.purge()} task(s)."


SCHEDULES = (
    Schedule(
        purge_task_progress,
        "Forget the progress pages of tasks started over a day ago",
        title="Forget old progress pages",
        daily_at=time(3),
    ),
)
