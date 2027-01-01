"""The parts of a step: putting them somewhere by hand, and their length."""

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ...models import Step, StepPart
from ...solver import in_minutes
from ..local_time import floor_minute, local_clock
from ..scheduler import replan, settle
from .common import MIN_LENGTH, PlannerError, check_length, overlapping


def fresh(part: StepPart) -> StepPart:
    """The part as it is stored now: a re-plan may have moved it, and stale times are never saved."""
    return StepPart.objects.select_related("step__series").get(pk=part.pk)


def pinned_in_order_check(part: StepPart, start: datetime, end: datetime) -> None:
    """What is fixed in a chain stays in order: a part can't be pinned before finished work or an earlier pin
    ends, nor after a later pin begins. Work that is not pinned never refuses a move: it is planned around the
    pins, and has no room (`StepPart.no_room`) when it no longer fits before one."""
    step = part.step
    fixed = Q(pinned=True) | Q(done_at__isnull=False) | Q(step__done_at__isnull=False)
    others = StepPart.objects.filter(fixed, step__series=step.series_id).exclude(pk=part.pk).select_related("step")
    for other in others.order_by("step__position", "index"):
        what = f"step {other.step.position}" if other.step_id != step.pk else f"part {other.index + 1} of this step"
        finished = other.done_at is not None or other.step.done_at is not None
        if (other.step.position, other.index) < (step.position, part.index):
            if start < other.end:
                how = "was finished" if finished else "has a fixed time until"
                raise PlannerError(f"{what.capitalize()} {how} {local_clock(other.end)}. Choose that time or later.")
        elif end > other.start:
            raise PlannerError(
                f"{what.capitalize()} comes after it and is fixed at {local_clock(other.start)}. "
                "End before that, or let that one be scheduled automatically."
            )


def _finished_in_order_check(part: StepPart, end: datetime) -> None:
    """Finished work keeps the order it was done in. It may overlap: that is how it looks when ticked late."""
    step = part.step
    others = StepPart.objects.filter(step__series=step.series_id, done_at__isnull=False).exclude(pk=part.pk)
    for other in others.select_related("step"):
        what = f"step {other.step.position}" if other.step_id != step.pk else f"part {other.index + 1} of this step"
        earlier = (other.step.position, other.index) < (step.position, part.index)
        if earlier and end < other.end:
            raise PlannerError(
                f"{what.capitalize()} was done before it and ended {local_clock(other.end)}. Move that one first."
            )
        if not earlier and end > other.end:
            raise PlannerError(
                f"{what.capitalize()} was done after it and ended {local_clock(other.end)}. End by then."
            )


def _correct_finished(part: StepPart, start: datetime | None, minutes: int | None) -> None:
    """Say when finished work really happened, and how long it took. A step that isn't finished keeps its length, so
    its rest changes with it."""
    start = part.start if start is None else floor_minute(start)
    length = in_minutes(part.length) if minutes is None else minutes
    if (start, length) == (part.start, in_minutes(part.length)):
        raise PlannerError("Nothing changed.")
    end = start + timedelta(minutes=length)
    if end > timezone.now():
        raise PlannerError("Finished work can't end in the future.")
    _finished_in_order_check(part, end)
    step = part.step
    others = step.parts.filter(done_at__isnull=False).exclude(pk=part.pk)
    done = length + sum(in_minutes(p.length) for p in others)
    if step.done_at is None and step.duration_minutes - done < MIN_LENGTH:
        raise PlannerError("That leaves nothing of the step to do: mark the rest as finished instead.")
    part.start, part.end, part.done_at = start, end, end
    part.save(update_fields=["start", "end", "done_at"])
    if step.done_at is not None:
        step.done_at = max([end, *(p.end for p in others)])
        step.duration_minutes = max(step.duration_minutes, done)
        step.save(update_fields=["done_at", "duration_minutes"])


def unpin_part(part: StepPart) -> None:
    """Let the planner place a part you pinned again."""
    with transaction.atomic():
        StepPart.objects.filter(pk=part.pk).update(pinned=False)
        replan()


def _pin(part: StepPart, start: datetime) -> None:
    """Keep a part at `start`, with the length it has."""
    part.start, part.end, part.pinned = start, start + part.length, True
    part.save(update_fields=["start", "end", "pinned"])


def _open_window(step: Step, start: datetime) -> None:
    """Work put earlier than its step's earliest start is your newer wish: the window then begins there, so that it never
    contradicts what you pinned, and unpinning doesn't send the work back."""
    if step.pinned_not_before is not None and start < step.pinned_not_before:
        step.pinned_not_before = None
    if step.not_before is not None and start < step.not_before:
        step.not_before = start
    step.save(update_fields=["pinned_not_before", "not_before"])


def _set_length(part: StepPart, minutes: int) -> None:
    """Make a part last `minutes`; its step's work changes by the difference."""
    step = part.step
    finished = sum(in_minutes(p.length) for p in step.parts.filter(done_at__isnull=False))
    total = step.duration_minutes + minutes - in_minutes(part.length)
    if total <= finished:
        raise PlannerError("The step can't be shorter than the work you already finished.")
    if step.splittable and minutes < min(step.min_part_minutes, total):
        raise PlannerError(f"Parts of this step can't be shorter than {step.min_part_minutes} minutes.")
    end = part.start + timedelta(minutes=minutes)
    if part.pinned and end > part.end:
        pinned_in_order_check(part, part.start, end)
    step.duration_minutes = total
    step.save(update_fields=["duration_minutes"])
    part.end = end
    part.save(update_fields=["end"])  # whether it is held stays as it was


def place_part(
    part: StepPart, start: datetime | None = None, minutes: int | None = None, *, fix: bool = False
) -> list[str]:
    """Put any part at `start`, make it last `minutes`, or both as one change; then re-plan around it. Returns the
    titles of what it now overlaps (both stay: pinned time may overlap anything).

    A finished part is history being corrected (`_correct_finished`): nothing is pinned and no overlap is reported. For
    unfinished ones: only a start you set pins it (one given together with a length has to be another than it has, or `fix` it).
    Before the earliest start of its step, it takes that along (`_open_window`). Pinned and finished
    work stays in order; what isn't pinned makes way, or has no room. Another length changes the step's work by the
    difference, so its other parts and the steps after it re-plan."""
    if minutes is not None:
        check_length(minutes)
    with transaction.atomic():
        part = fresh(part)
        if part.done_at is not None:
            _correct_finished(part, start, minutes)
            settle()
            return []
        length = in_minutes(part.length) if minutes is None else minutes
        resized = length != in_minutes(part.length)
        if start is not None:
            start = floor_minute(start)
            if minutes is not None and start == part.start and not part.no_room and not fix:
                start = None  # (without room it has no time yet, only a place to be seen)
        if start is None and not resized:
            raise PlannerError("Nothing changed.")
        if start is not None:
            pinned_in_order_check(part, start, start + timedelta(minutes=length))
            _pin(part, start)
            _open_window(part.step, start)
        if resized:
            _set_length(part, length)
        plan = settle().plan
    if part.no_room and not part.pinned:
        return []  # it took no time there
    return overlapping(plan, part.start, part.end, exclude=part.step.series_id)
