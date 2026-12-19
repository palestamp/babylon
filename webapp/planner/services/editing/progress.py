"""Finishing steps and parts, and taking that back. Steps finish in order: none is skipped."""

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from ...models import Step, StepPart
from ..local_time import floor_minute
from ..scheduler import replan
from .common import PlannerError
from .parts import fresh


def _open_step_check(step: Step) -> None:
    """Steps are never skipped: only the first step that isn't finished can progress."""
    if Step.objects.filter(series=step.series_id, done_at__isnull=True).order_by("position").first() != step:
        raise PlannerError("Finish the earlier steps first.")


def _latest_finished_check(step: Step) -> None:
    """Only the latest finished work can be taken back: nothing after this step may have progressed."""
    later = Step.objects.filter(series=step.series_id, position__gt=step.position)
    if (
        later.filter(done_at__isnull=False).exists()
        or StepPart.objects.filter(step__in=later, done_at__isnull=False).exists()
    ):
        raise PlannerError("Only the latest finished step can be reopened.")


def set_done(step: Step, done: bool, now: datetime | None = None) -> None:
    """Finish the first open step, or reopen the latest finished one (steps are never skipped)."""
    now = now or timezone.now()
    with transaction.atomic():
        if done:
            _open_step_check(step)
            _finish(step, now)
        else:
            if not Step.objects.filter(pk=step.pk, done_at__isnull=False).exists():
                raise PlannerError("Only the latest finished step can be reopened.")
            _latest_finished_check(step)
            latest = step.parts.filter(done_at__isnull=False).order_by("-index").first()
            if latest is not None:
                latest.done_at = None
                latest.save(update_fields=["done_at"])
            _mark_done(step, None)
        replan(now)


def _mark_done(step: Step, when: datetime | None) -> None:
    """Only the mark: the parts of the step are the caller's."""
    step.done_at = when
    if when is not None:
        step.unplaceable = False
    step.save(update_fields=["done_at", "unplaceable"])


def _finish(step: Step, now: datetime) -> None:
    """Every part is done, and the work ended when you ticked it: parts already over keep their time, and the rest (a
    part under way, or ahead) collapses into one that ended now, so nothing finished lies in the future and the rest of
    the chain can follow at once."""
    parts = list(step.parts.all())
    over = [p for p in parts if p.done_at is not None or p.end <= now]
    under_way = [p for p in parts if p not in over]
    for part in over:
        part.done_at = part.done_at or now
        part.pinned = False
    StepPart.objects.bulk_update(over, ["done_at", "pinned"])
    # a step that was never placed happened just now
    left = sum((p.length for p in under_way), timedelta()) if parts else step.length
    if left:
        StepPart.objects.filter(pk__in=[p.pk for p in under_way]).delete()
        end = floor_minute(now)
        StepPart.objects.create(step=step, index=len(over), start=end - left, end=end, done_at=now)
    _mark_done(step, now)


def set_part_done(part: StepPart, done: bool, now: datetime | None = None) -> None:
    """Finish a part (the first unfinished one of the first open step) or reopen the latest finished part."""
    now = now or timezone.now()
    with transaction.atomic():
        part = fresh(part)
        step = part.step
        if done:
            _open_step_check(step)
            if step.parts.filter(done_at__isnull=True).order_by("index").first() != part:
                raise PlannerError("Finish the earlier parts first.")
            if part.end > now:
                # not over yet: the work ended when you ticked it, so nothing finished lies in the future
                length = part.length
                part.end = floor_minute(now)
                part.start = part.end - length
            part.done_at = now
            part.pinned = False
            part.save(update_fields=["done_at", "start", "end", "pinned"])
            if not step.parts.filter(done_at__isnull=True).exists():
                _mark_done(step, now)
        else:
            if step.parts.filter(done_at__isnull=False).order_by("-index").first() != part:
                raise PlannerError("Only the latest finished part can be reopened.")
            _latest_finished_check(step)
            part.done_at = None
            part.save(update_fields=["done_at"])
            if step.done_at is not None:
                _mark_done(step, None)
        replan(now)
