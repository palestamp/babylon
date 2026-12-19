"""The parts of a step: putting them somewhere by hand, and their length."""

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q

from ...models import StepPart
from ...solver import in_minutes
from ..local_time import floor_minute, local_clock
from ..scheduler import replan, settle
from .common import PlannerError, check_length, overlapping


def fresh(part: StepPart) -> StepPart:
    """The part as it is stored now: a re-plan may have moved it, and stale times are never saved."""
    return StepPart.objects.select_related("step__series").get(pk=part.pk)


def _movable(part: StepPart) -> StepPart:
    """The stored part, unless it is finished."""
    part = fresh(part)
    if part.done_at is not None or part.step.done_at is not None:
        raise PlannerError("Finished work can't be moved.")
    return part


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
                how = "was finished" if finished else "is pinned until"
                raise PlannerError(f"{what.capitalize()} {how} {local_clock(other.end)}. Move it there or later.")
        elif end > other.start:
            raise PlannerError(
                f"{what.capitalize()} comes after it and is pinned at {local_clock(other.start)}. "
                "End before that, or unpin it."
            )


def unpin_part(part: StepPart) -> None:
    """Let the planner place a part you pinned again."""
    with transaction.atomic():
        StepPart.objects.filter(pk=part.pk).update(pinned=False)
        replan()


def _pin(part: StepPart, start: datetime) -> None:
    """Keep a part at `start`, with the length it has."""
    part.start, part.end, part.pinned = start, start + part.length, True
    part.save(update_fields=["start", "end", "pinned"])


def _set_length(part: StepPart, minutes: int) -> None:
    """Make a part last `minutes`; its step's work changes by the difference."""
    step, old = part.step, in_minutes(part.length)
    if minutes == old:
        raise PlannerError("That is the length it already has.")
    finished = sum(in_minutes(p.length) for p in step.parts.filter(done_at__isnull=False))
    total = step.duration_minutes + minutes - old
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


def set_part_time(part: StepPart, start: datetime) -> list[str]:
    """Put any unfinished part at `start` (its length kept) and keep it there, then re-plan around it. Pinned
    and finished work stays in order; what isn't pinned makes way, or has no room. Returns the titles of what it now
    overlaps (both stay: pinned time may overlap anything)."""
    start = floor_minute(start)
    with transaction.atomic():
        part = _movable(part)
        pinned_in_order_check(part, start, start + part.length)
        _pin(part, start)
        plan = settle().plan
    return overlapping(plan, part.start, part.end, exclude=part.step.series_id)


def resize_part(part: StepPart, minutes: int) -> list[str]:
    """Make an unfinished part last `minutes`. The step's work changes by the difference (so its other parts and
    the steps after it re-plan). Only a start time you set counts as placing it by hand: if it was held it stays
    held, otherwise the planner places it. Returns the titles of what it overlaps."""
    check_length(minutes)
    with transaction.atomic():
        part = _movable(part)
        _set_length(part, minutes)
        plan = settle().plan
    if part.no_room and not part.pinned:
        return []  # it took no time there
    return overlapping(plan, part.start, part.end, exclude=part.step.series_id)


def place_part(part: StepPart, start: datetime, end: datetime) -> list[str]:
    """Put an unfinished part at exactly `start` until `end`, as one change (its step's work changes by the
    difference in length). Returns the titles of what it overlaps."""
    start, end = floor_minute(start), floor_minute(end)
    minutes = in_minutes(end - start)
    check_length(minutes)
    with transaction.atomic():
        part = _movable(part)
        moved = part.start != start or part.no_room  # without room it has no time yet, only a place to be seen
        resized = minutes != in_minutes(part.length)
        if not moved and not resized:
            raise PlannerError("Nothing changed.")
        if moved:
            pinned_in_order_check(part, start, end)
            _pin(part, start)
        if resized:
            _set_length(part, minutes)
        plan = settle().plan
    return overlapping(plan, start, end, exclude=part.step.series_id)
