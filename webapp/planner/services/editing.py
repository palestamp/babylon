"""Changes made from the pages. Each one writes and then re-places everything (see `scheduler.replan`)."""

from datetime import datetime

from django.db import transaction
from django.utils import timezone

from ..forms import SeriesForm, StepForm
from ..models import Series, Skip, Step
from .scheduler import current, replan


class PlannerError(Exception):
    """A change that is not allowed, with a message that is safe to show."""


def save_series(form: SeriesForm) -> Series:
    with transaction.atomic():
        series: Series = form.save()
        replan()
    return series


def delete_series(series: Series) -> None:
    with transaction.atomic():
        series.delete()
        replan()


def add_step(series: Series, form: StepForm) -> Step:
    if series.kind != Series.Kind.CHAIN:
        raise PlannerError("Only a chain has steps.")
    with transaction.atomic():
        last = series.steps.order_by("-position").first()
        step: Step = form.save(commit=False)
        step.series = series
        step.position = last.position + 1 if last else 1
        step.save()
        replan()
    return step


def save_step(form: StepForm) -> Step:
    with transaction.atomic():
        step: Step = form.save()
        replan()
    return step


def delete_step(step: Step) -> None:
    with transaction.atomic():
        step.delete()
        replan()


def set_done(step: Step, done: bool, now: datetime | None = None) -> None:
    """Finish the first open step, or reopen the latest finished one (steps are never skipped)."""
    now = now or timezone.now()
    steps = list(step.series.steps.order_by("position"))
    with transaction.atomic():
        if done:
            first_open = next((s for s in steps if s.done_at is None), None)
            if first_open is None or first_open.pk != step.pk:
                raise PlannerError("Finish the earlier steps first.")
            step.done_at = now
            if step.start is None or step.start > now:
                # finished early: it happened now, so the rest of the chain can follow sooner
                step.start = now.replace(second=0, microsecond=0)
                step.end = step.start + step.length
                step.unplaceable = False
            step.save(update_fields=["done_at", "start", "end", "unplaceable"])
        else:
            last_done = next((s for s in reversed(steps) if s.done_at is not None), None)
            if last_done is None or last_done.pk != step.pk:
                raise PlannerError("Only the latest finished step can be reopened.")
            step.done_at = None
            step.save(update_fields=["done_at"])
        replan(now)


def move_step(step: Step, when: datetime | None) -> None:
    """Not before `when` (or free again with None); the steps after it follow."""
    if step.done_at is not None:
        raise PlannerError("A finished step can't be moved.")
    with transaction.atomic():
        step.pinned_not_before = when
        step.save(update_fields=["pinned_not_before"])
        replan()


def skip_occurrence(series: Series, start: datetime) -> None:
    _, result = current()
    if not any(o.series.pk == series.pk and o.start == start for o in result.occurrences):
        raise PlannerError("No such occurrence.")
    with transaction.atomic():
        Skip.objects.get_or_create(series=series, original_start=start)
        replan()


def restore_occurrence(skip: Skip) -> None:
    with transaction.atomic():
        skip.delete()
        replan()
