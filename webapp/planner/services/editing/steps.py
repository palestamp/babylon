"""The steps of a chain: their order, and when they may start."""

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from ...forms import StepForm
from ...models import Series, Step, StepPart
from ..local_time import floor_minute, local_clock
from ..overview import movable_from
from ..scheduler import replan
from .common import POSTPONE_HOW, PlannerError
from .parts import pinned_in_order_check


def _movable_from(steps: list[Step]) -> int:
    """The index of the first step that may be moved, or have something put in front of it."""
    finished = StepPart.objects.filter(step__in=steps, done_at__isnull=False)
    return movable_from(steps, set(finished.values_list("step_id", flat=True)))


def _renumber(steps: list[Step]) -> None:
    """Give the steps the places 1..N in this order. A step's place is unique within its series, so they first
    move out of the way."""
    offset = max((step.position for step in steps), default=0) + len(steps)
    Step.objects.filter(pk__in=[step.pk for step in steps]).update(position=F("position") + offset)
    for number, step in enumerate(steps, start=1):
        step.position = number
    Step.objects.bulk_update(steps, ["position"])


def add_step(series: Series, form: StepForm, after: int | None = None) -> Step:
    """Add a step at the end, or right after the step `after` (never in front of work already started)."""
    if series.kind != Series.Kind.CHAIN:
        raise PlannerError("Only a chain has steps.")
    with transaction.atomic():
        steps = list(series.steps.order_by("position"))
        index = len(steps)
        if after is not None:
            earlier = next((i for i, step in enumerate(steps) if step.pk == after), None)
            if earlier is None:
                raise PlannerError("That step is not in this series.")
            index = earlier + 1
            if index < _movable_from(steps):
                raise PlannerError("That is before work you already started: choose a later place.")
        step: Step = form.save(commit=False)
        step.series = series
        step.position = steps[-1].position + 1 if steps else 1
        step.save()
        steps.insert(index, step)
        if index < len(steps) - 1:
            _renumber(steps)
        replan()
    return step


def move_step_to(step: Step, place: int) -> None:
    """Put `step` at the 1-based `place` among the steps of its series. Steps with finished work keep their
    place, and nothing goes in front of them; what belongs to the step (its pin, its deadline, its parts) goes
    with it."""
    with transaction.atomic():
        steps = list(Step.objects.filter(series=step.series_id).order_by("position"))
        if step not in steps:
            raise PlannerError("No such step.")
        current = steps.index(step)
        floor = _movable_from(steps)
        if current < floor:
            raise PlannerError(f"Step {step.position} is already under way and stays where it is.")
        target = max(0, min(place - 1, len(steps) - 1))
        if target < floor:
            raise PlannerError(f"It can't go in front of work you already started: choose place {floor + 1} or later.")
        if target == current:
            raise PlannerError("It is already there.")
        steps.insert(target, steps.pop(current))
        _renumber(steps)
        for part in StepPart.objects.filter(step=step, pinned=True, done_at__isnull=True).select_related("step"):
            try:
                pinned_in_order_check(part, part.start, part.end)
            except PlannerError as error:
                raise PlannerError(
                    f"It is pinned at {local_clock(part.start)}, which is out of order there: unpin it first."
                ) from error
        replan()


def save_step(form: StepForm) -> Step:
    with transaction.atomic():
        step: Step = form.save()
        replan()
    return step


def delete_step(step: Step) -> None:
    with transaction.atomic():
        step.delete()
        replan()


def move_step(step: Step, when: datetime | None) -> None:
    """Not before `when` (or free again with None); the steps after it follow."""
    if step.done_at is not None:
        raise PlannerError("A finished step can't be moved.")
    with transaction.atomic():
        step.pinned_not_before = when
        step.save(update_fields=["pinned_not_before"])
        step.parts.update(pinned=False)  # moving it unpins its parts
        replan()


def postpone_step(step: Step, how: str, now: datetime | None = None) -> None:
    """Push a step (and so its tail) to later: not before an hour from now, tomorrow 00:00, or next Monday 00:00."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    match how:
        case "hour":
            when = floor_minute(now + timedelta(hours=1))
        case "tomorrow":
            when = midnight + timedelta(days=1)
        case "week":
            when = midnight + timedelta(days=7 - local.weekday())
        case _:
            raise PlannerError(POSTPONE_HOW)
    move_step(step, when)
