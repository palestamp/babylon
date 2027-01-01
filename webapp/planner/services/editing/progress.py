"""Finishing steps and parts, and taking that back. Steps finish in order: none is skipped."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ...models import Step, StepPart
from ...solver import in_minutes
from ..amounts import work_left
from ..local_time import floor_minute, on_wall, wall
from ..scheduler import replan, settle
from .common import MIN_LENGTH, PlannerError
from .parts import fresh, number_of

# how soon the rest of a partly done part may continue
RESUME = {"now": "as soon as possible", "hour": "in an hour", "two_hours": "in two hours", "tomorrow": "tomorrow"}


def resume_time(resume: str, now: datetime) -> datetime | None:
    """The earliest moment the rest may start (None: as soon as it fits): `resume` is a key of `RESUME`."""
    if resume == "now":
        return None
    if resume == "tomorrow":
        return on_wall(datetime.combine(wall(now).date() + timedelta(days=1), time()))
    hours = {"hour": 1, "two_hours": 2}.get(resume)
    if hours is None:
        raise PlannerError("Choose when to resume.")
    return floor_minute(now) + timedelta(hours=hours)


def _open_step_check(step: Step) -> None:
    """Steps are never skipped: only the first step that isn't finished can progress."""
    first = Step.objects.filter(series=step.series_id, done_at__isnull=True).order_by("position").first()
    if first is None:
        raise PlannerError("This step is already completed.")
    if first != step:
        raise PlannerError(f"Complete “{first.title}” first.")


def _latest_finished_check(step: Step) -> None:
    """Only the latest finished work can be taken back: nothing after this step may have progressed."""
    later = Step.objects.filter(series=step.series_id, position__gt=step.position)
    if (
        later.filter(done_at__isnull=False).exists()
        or StepPart.objects.filter(step__in=later, done_at__isnull=False).exists()
    ):
        raise PlannerError("Only the most recently completed step can be reopened.")


def set_done(step: Step, done: bool, now: datetime | None = None) -> None:
    """Finish the first open step, or reopen the latest finished one (steps are never skipped)."""
    now = now or timezone.now()
    with transaction.atomic():
        if done:
            _open_step_check(step)
            _finish(step, now)
        else:
            if not Step.objects.filter(pk=step.pk, done_at__isnull=False).exists():
                raise PlannerError("Only the most recently completed step can be reopened.")
            _latest_finished_check(step)
            latest = step.parts.filter(done_at__isnull=False).order_by("-index").first()
            if latest is not None:
                latest.done_at = latest.amount = None
                latest.save(update_fields=["done_at", "amount"])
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


def _next_part_check(part: StepPart) -> None:
    """Only the first unfinished part of the first open step can progress."""
    _open_step_check(part.step)
    first = part.step.parts.filter(done_at__isnull=True).order_by("index").first()
    if first is not None and first != part:
        raise PlannerError(f"Complete block {number_of(first)} first.")


def _tick(part: StepPart, length: timedelta, now: datetime, amount: int | None = None) -> None:
    """Finish `length` of a part (more than it has: work of the parts after it). One that isn't over ended when ticked, so
    nothing finished lies in the future; one that is over keeps its start. `amount` is how much of its step that was, in
    the step's unit (None: what the time stands for)."""
    if amount is None:
        left = work_left(part.step, part.step.parts.all())
        amount = left.amount_for(in_minutes(length)) if left is not None else None
    if max(part.end, part.start + length) > now:
        part.end = floor_minute(now)
        part.start = part.end - length
    else:
        part.end = part.start + length
    part.done_at = now
    part.pinned = False
    part.amount = amount
    part.save(update_fields=["done_at", "start", "end", "pinned", "amount"])


def set_part_done(part: StepPart, done: bool, now: datetime | None = None) -> None:
    """Finish a part (the first unfinished one of the first open step) or reopen the latest finished part."""
    now = now or timezone.now()
    with transaction.atomic():
        part = fresh(part)
        step = part.step
        if done:
            _next_part_check(part)
            _tick(part, part.length, now)
            if not step.parts.filter(done_at__isnull=True).exists():
                _mark_done(step, now)
        else:
            if step.parts.filter(done_at__isnull=False).order_by("-index").first() != part:
                raise PlannerError("Only the most recently completed block can be reopened.")
            _latest_finished_check(step)
            part.done_at = part.amount = None
            part.save(update_fields=["done_at", "amount"])
            if step.done_at is not None:
                _mark_done(step, None)
        replan(now)


def _open_part(part: StepPart) -> StepPart:
    """The part as stored, if some of it can be finished now."""
    part = fresh(part)
    if part.done_at is not None:
        raise PlannerError("This block is already completed.")
    _next_part_check(part)
    return part


def _finish_some(
    part: StepPart, minutes: int, earliest: datetime | None, now: datetime, amount: int | None = None
) -> datetime | None:
    """`minutes` of the part are history, and what is left of its step is planned again, not before `earliest`. Returns
    where that starts now (None: it has no time)."""
    step = part.step
    rest = in_minutes(part.length) - minutes
    _tick(part, timedelta(minutes=minutes), now, amount)
    if rest > 0:
        # a pinned part can be longer than its step: the step grows, so the rest doesn't vanish
        held = step.parts.filter(Q(done_at__isnull=False) | Q(pinned=True))
        step.duration_minutes = max(step.duration_minutes, sum(in_minutes(p.length) for p in held) + rest)
    step.pinned_not_before = earliest and max(earliest, step.pinned_not_before or earliest)
    if earliest is None and step.not_before is not None and step.not_before > now:
        step.not_before = None  # right away: you began before the earliest start you once gave it
    step.save(update_fields=["duration_minutes", "pinned_not_before", "not_before"])
    placement = settle(now).plan.placements[step.pk]
    return min((p.start for p in placement.parts if not (p.done or p.pinned or p.no_room)), default=None)


def set_part_partly_done(part: StepPart, minutes: int, resume: str, now: datetime | None = None) -> datetime | None:
    """Finish only `minutes` of the next part: that much is history, and the rest of it is work to plan again, not
    before `resume` (a key of `RESUME`; a later earliest start of the step stays, but "now" lifts it). Returns where the rest now starts (None:
    it has no time)."""
    now = now or timezone.now()
    earliest = resume_time(resume, now)
    with transaction.atomic():
        part = _open_part(part)
        most = in_minutes(part.length) - MIN_LENGTH
        if most < MIN_LENGTH:
            raise PlannerError("This block is too short to log part of it. Complete the block instead.")
        if not MIN_LENGTH <= minutes <= most:
            raise PlannerError(f"Enter a number from {MIN_LENGTH} to {most} minutes.")
        return _finish_some(part, minutes, earliest, now)


@dataclass(frozen=True)
class AmountDone:
    amount: int
    minutes: int  # what it counted for
    finished: bool  # that was all of the step
    start: datetime | None  # where the rest now starts (None: it has no time)


def set_part_amount_done(
    part: StepPart, amount: int, resume: str, now: datetime | None = None, *, reached: bool = False
) -> AmountDone:
    """Like `set_part_partly_done`, but said in the step's own unit (30 pages): it counts for its share of the minutes the
    step has left. It may be more than the part was planned for; everything that is left finishes the step.
    With `reached`, `amount` is where you are now in the whole step (page 80 of 310), not how much you did since."""
    now = now or timezone.now()
    earliest = resume_time(resume, now)
    with transaction.atomic():
        part = _open_part(part)
        step = part.step
        left = work_left(step, step.parts.all())
        if left is None or step.amount is None:
            raise PlannerError("This step tracks progress in minutes only.")
        if reached:
            before = step.amount - left.amount
            if not before < amount <= step.amount:
                raise PlannerError(f"Enter a total from {before + 1} to {step.amount}.")
            amount -= before
        if not 1 <= amount <= left.amount:
            raise PlannerError(f"Enter a number from 1 to {left.amount}. That is how many {left.unit} remain.")
        if amount == left.amount:
            _finish(step, now)
            settle(now)
            return AmountDone(amount, left.minutes, True, None)
        if left.minutes < 2 * MIN_LENGTH:
            raise PlannerError(
                "Too little time remains to log partial progress. Complete the step, or increase its duration."
            )
        minutes, length = left.minutes_for(amount), in_minutes(part.length)
        if 0 < length - minutes < MIN_LENGTH:
            minutes = length  # no crumbs
        minutes = min(max(minutes, MIN_LENGTH), left.minutes - MIN_LENGTH)
        return AmountDone(amount, minutes, False, _finish_some(part, minutes, earliest, now, amount))
