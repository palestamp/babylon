"""The steps of a chain: their order, and the window each may be worked on in."""

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from ...forms import StepForm
from ...models import DEADLINE_TOO_EARLY, Series, Step, StepPart
from ..local_time import floor_minute
from ..overview import movable_from
from ..scheduler import replan
from ..windows import on_day, own_start
from .common import PlannerError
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
        raise PlannerError("Steps can only be added to projects.")
    with transaction.atomic():
        steps = list(series.steps.order_by("position"))
        index = len(steps)
        if after is not None:
            earlier = next((i for i, step in enumerate(steps) if step.pk == after), None)
            if earlier is None:
                raise PlannerError("That step belongs to another project.")
            index = earlier + 1
            if index < _movable_from(steps):
                raise PlannerError("You've already started later steps. Choose a later position.")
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
            raise PlannerError("This step no longer exists.")
        current = steps.index(step)
        floor = _movable_from(steps)
        if current < floor:
            raise PlannerError(f"“{step.title}” is already in progress and can't be reordered.")
        target = max(0, min(place - 1, len(steps) - 1))
        if target < floor:
            raise PlannerError(f"Earlier steps are already in progress. Choose position {floor + 1} or later.")
        if target == current:
            raise PlannerError("This step is already in that position.")
        steps.insert(target, steps.pop(current))
        _renumber(steps)
        for part in StepPart.objects.filter(step=step, pinned=True, done_at__isnull=True).select_related("step"):
            try:
                pinned_in_order_check(part, part.start, part.end)
            except PlannerError as error:
                raise PlannerError(
                    f"This step has a block fixed on {on_day(part.start)}, which would be out of order. "
                    "Schedule it automatically first."
                ) from error
        replan()


def save_step(form: StepForm) -> Step:
    with transaction.atomic():
        if "not_before" in form.changed_data:  # it is the whole of the earliest start, a wait you asked for included
            form.instance.pinned_not_before = None
        step: Step = form.save()
        if "unit" in form.changed_data:
            step.parts.update(amount=None)  # they counted something else: their time says how much it was
        if "not_before" in form.changed_data:
            _release_before(step, step.not_before)
        replan()
    return step


def save_notes(step: Step, text: str) -> bool:
    """The description of a step. It says nothing about time, so the plan stays as it is. Whether it is another one."""
    text = text.replace("\r\n", "\n")  # as a form posts it
    if text == step.description.replace("\r\n", "\n"):
        return False
    step.description = text
    step.save(update_fields=["description"])
    return True


def _release_before(step: Step, start: datetime | None) -> list[datetime]:
    """Let go of what you pinned before the step's new earliest start. Returns where that was."""
    if start is None:
        return []
    early = step.parts.filter(done_at__isnull=True, pinned=True, start__lt=start)
    released = list(early.order_by("index").values_list("start", flat=True))
    early.update(pinned=False)
    return released


@dataclass(frozen=True)
class WindowSaved:
    changed: bool
    released: list[datetime]  # where the parts were that you had pinned before the new earliest start


def _same_minute(one: datetime | None, other: datetime | None) -> bool:
    """A form says no seconds."""
    if one is None or other is None:
        return one is other
    return floor_minute(one) == floor_minute(other)


def set_window(
    step: Step, start: datetime | None, deadline: datetime | None, now: datetime | None = None
) -> WindowSaved:
    """When the rest of a step may be worked on: not before `start`, and finished by `deadline` (None: no such limit). Both
    together are one change. What isn't another than it was stays as it is stored: a new deadline alone neither rewrites
    the earliest start nor lets go of what you pinned. A new earliest start lets go of the pins before it, and only those."""
    now = now or timezone.now()
    with transaction.atomic():
        step = Step.objects.get(pk=step.pk)
        if step.done_at is not None:
            raise PlannerError("The dates of a completed step can't be changed.")
        if start is not None and deadline is not None and deadline <= start:
            raise PlannerError(DEADLINE_TOO_EARLY)
        # (a wait that ran out while its form was open is still the start that form showed)
        wait = step.pinned_not_before
        waited = wait is not None and _same_minute(start, wait) and (step.not_before is None or step.not_before <= wait)
        new_start = not waited and not _same_minute(start, own_start(step, now))
        new_deadline = not _same_minute(deadline, step.deadline)
        if not new_start and not new_deadline:
            return WindowSaved(False, [])
        released: list[datetime] = []
        if new_start:
            step.not_before, step.pinned_not_before = start, None
            released = _release_before(step, start)
        if new_deadline:
            step.deadline = deadline
        step.save(update_fields=["not_before", "pinned_not_before", "deadline"])
        replan(now)
    return WindowSaved(True, released)


def move_step(step: Step, when: datetime | None) -> WindowSaved:
    """Only its earliest start: the rest of the step not before `when`; the steps after it follow."""
    return set_window(step, when, step.deadline)


def delete_step(step: Step) -> None:
    with transaction.atomic():
        step.delete()
        replan()
