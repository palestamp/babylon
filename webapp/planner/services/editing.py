"""Changes made from the pages. Each one writes and then re-places everything (see `scheduler.replan`)."""

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from ..forms import SeriesForm, StepForm
from ..models import Series, Skip, Step, StepPart
from .scheduler import Occurrence, current, replan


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


def _floor_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def _open_step_check(step: Step) -> None:
    """Steps are never skipped: only the first step that isn't finished can progress."""
    first_open = next((s for s in step.series.steps.order_by("position") if s.done_at is None), None)
    if first_open is None or first_open.pk != step.pk:
        raise PlannerError("Finish the earlier steps first.")


def _latest_finished_check(step: Step) -> None:
    """Only the latest finished work can be taken back: nothing after this step may have progressed."""
    later = Step.objects.filter(series=step.series, position__gt=step.position)
    if (
        later.filter(done_at__isnull=False).exists()
        or StepPart.objects.filter(step__in=later, done_at__isnull=False).exists()
    ):
        raise PlannerError("Only the latest finished step can be reopened.")


def set_done(step: Step, done: bool, now: datetime | None = None) -> None:
    """Finish the first open step, or reopen the latest finished one (steps are never skipped).

    Finishing marks every part done, and the work ended when you ticked it: parts already over keep their
    time, and the rest (a part under way, or ahead) collapses into one that ended now, so nothing finished lies
    in the future and the rest of the chain can follow at once.
    """
    now = now or timezone.now()
    with transaction.atomic():
        if done:
            _open_step_check(step)
            parts = list(step.parts.all())
            over = [p for p in parts if p.done_at is not None or p.end <= now]
            under_way = [p for p in parts if p not in over]
            for part in over:
                part.done_at = part.done_at or now
                part.committed = False
            if over:
                StepPart.objects.bulk_update(over, ["done_at", "committed"])
            left = sum((p.length for p in under_way), timedelta())
            if not parts:
                left = step.length  # never placed: it happened just now
            if left > timedelta():
                StepPart.objects.filter(pk__in=[p.pk for p in under_way]).delete()
                end = _floor_minute(now)
                StepPart.objects.create(step=step, index=len(over), start=end - left, end=end, done_at=now)
            step.done_at = now
            step.unplaceable = False
            step.save(update_fields=["done_at", "unplaceable"])
        else:
            last_done = next(
                (s for s in reversed(list(step.series.steps.order_by("position"))) if s.done_at is not None), None
            )
            if last_done is None or last_done.pk != step.pk:
                raise PlannerError("Only the latest finished step can be reopened.")
            _latest_finished_check(step)
            latest = step.parts.filter(done_at__isnull=False).order_by("-index").first()
            if latest is not None:
                latest.done_at = None
                latest.save(update_fields=["done_at"])
            step.done_at = None
            step.save(update_fields=["done_at"])
        replan(now)


def set_part_done(part: StepPart, done: bool, now: datetime | None = None) -> None:
    """Finish a part (the first unfinished one of the first open step) or reopen the latest finished part."""
    now = now or timezone.now()
    with transaction.atomic():
        part = StepPart.objects.select_related("step__series").get(pk=part.pk)  # never save stale times
        step = part.step
        siblings = list(step.parts.order_by("index"))
        if done:
            _open_step_check(step)
            first_open = next((p for p in siblings if p.done_at is None), None)
            if first_open is None or first_open.pk != part.pk:
                raise PlannerError("Finish the earlier parts first.")
            fields = ["done_at"]
            if part.end > now:
                # not over yet: the work ended when you ticked it, so nothing finished lies in the future
                length = part.length
                part.end = _floor_minute(now)
                part.start = part.end - length
                fields += ["start", "end"]
            part.done_at = now
            part.committed = False
            part.save(update_fields=[*fields, "committed"])
            if not step.parts.filter(done_at__isnull=True).exists():
                step.done_at = now
                step.unplaceable = False
                step.save(update_fields=["done_at", "unplaceable"])
        else:
            last_done = next((p for p in reversed(siblings) if p.done_at is not None), None)
            if last_done is None or last_done.pk != part.pk:
                raise PlannerError("Only the latest finished part can be reopened.")
            _latest_finished_check(step)
            part.done_at = None
            part.save(update_fields=["done_at"])
            if step.done_at is not None:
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
        step.parts.update(committed=False)  # moving it releases it
        replan()


def set_part_committed(part: StepPart, committed: bool) -> None:
    """Commit to the first unfinished part of the first open step at the time it is planned (it then never
    moves), or release it."""
    with transaction.atomic():
        part = StepPart.objects.select_related("step__series").get(pk=part.pk)
        if committed:
            _open_step_check(part.step)
            first = part.step.parts.filter(done_at__isnull=True).order_by("index").first()
            if first is None or first.pk != part.pk:
                raise PlannerError("Finish the earlier parts first.")
        part.committed = committed
        part.save(update_fields=["committed"])
        replan()


def set_part_time(part: StepPart, start: datetime) -> list[str]:
    """Put the next part at `start` (its length kept) and commit to it, then re-plan around it. Returns the
    titles of other events it overlaps (something of higher priority holds that time, but the part stays)."""
    start = _floor_minute(start)
    with transaction.atomic():
        part = StepPart.objects.select_related("step__series").get(pk=part.pk)
        _open_step_check(part.step)
        siblings = list(part.step.parts.order_by("index"))
        first = next((p for p in siblings if p.done_at is None), None)
        if first is None or first.pk != part.pk:
            raise PlannerError("Finish the earlier parts first.")
        finished_end = max((p.end for p in siblings if p.done_at is not None), default=None)
        if finished_end is not None and start < finished_end:
            raise PlannerError("That is before the end of the part you already finished.")
        length = part.length
        part.start, part.end, part.committed = start, start + length, True
        part.save(update_fields=["start", "end", "committed"])
        replan()
    _, result = current()
    end = start + length
    return sorted(
        {
            o.series.title
            for o in result.occurrences
            if not o.suppressed and o.step is None and o.start < end and o.end > start
        }
    )


def _find_occurrence(series: Series, original: datetime) -> Occurrence:
    """`original` is where the occurrence was before any change (what the pages post)."""
    _, result = current()
    found = next(
        (o for o in result.occurrences if o.series.pk == series.pk and (o.moved_from or o.start) == original), None
    )
    if found is None:
        raise PlannerError("No such occurrence.")
    return found


POSTPONE = {"hour": "in an hour", "tomorrow": "until tomorrow", "week": "until next week"}


def _step_postponed_to(how: str, now: datetime) -> datetime:
    """The "not before" a postponed step gets: an hour from now, tomorrow 00:00, or next Monday 00:00 (local)."""
    local = timezone.localtime(now)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if how == "hour":
        return _floor_minute(now + timedelta(hours=1))
    if how == "tomorrow":
        return midnight + timedelta(days=1)
    if how == "week":
        return midnight + timedelta(days=7 - local.weekday())
    raise PlannerError("Postpone it by an hour, to tomorrow or to next week.")


def postpone_step(step: Step, how: str, now: datetime | None = None) -> None:
    """Push a step (and so its tail) to later: it is not placed before the time `how` gives."""
    move_step(step, _step_postponed_to(how, now or timezone.now()))


def postpone_occurrence(series: Series, original: datetime, how: str) -> list[str]:
    """Move one occurrence of a recurring or single event later by an hour, a day or a week (same time of day)."""
    shown = _find_occurrence(series, original).start
    delta = {"hour": timedelta(hours=1), "tomorrow": timedelta(days=1), "week": timedelta(days=7)}.get(how)
    if delta is None:
        raise PlannerError("Postpone it by an hour, to tomorrow or to next week.")
    return move_occurrence(series, original, timezone.localtime(shown) + delta)


def start_part(part: StepPart, now: datetime | None = None) -> list[str]:
    """ "I'm at it": a part that has started is committed where it is; one still ahead is brought to now (and
    committed), so the rest of the chain follows from there. Returns what it overlaps, like `set_part_time`."""
    now = now or timezone.now()
    part = StepPart.objects.get(pk=part.pk)
    if part.start <= now:
        set_part_committed(part, True)
        return []
    return set_part_time(part, now)


def skip_occurrence(series: Series, start: datetime) -> None:
    _find_occurrence(series, start)
    with transaction.atomic():
        Skip.objects.update_or_create(series=series, original_start=start, defaults={"moved_to": None})
        replan()


def move_occurrence(series: Series, original: datetime, to: datetime) -> list[str]:
    """Hold one occurrence of a recurring series at `to` this once. Returns the titles of the events it
    overlaps there (something of higher priority wins that time and the occurrence shows as overridden)."""
    to = _floor_minute(to)
    _find_occurrence(series, original)
    if to == original:
        raise PlannerError("That is where it already is.")
    with transaction.atomic():
        Skip.objects.update_or_create(series=series, original_start=original, defaults={"moved_to": to})
        replan()
    _, result = current()
    end = to + timedelta(minutes=series.duration_minutes or 0)
    return sorted(
        {
            o.series.title
            for o in result.occurrences
            if o.series.pk != series.pk and o.start < end and o.end > to and not o.suppressed
        }
    )


def restore_occurrence(skip: Skip) -> None:
    with transaction.atomic():
        skip.delete()
        replan()
