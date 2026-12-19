"""Changes made from the pages. Each one writes and then re-places everything (see `scheduler.replan`)."""

import re
from datetime import UTC, datetime, timedelta

from dateutil.rrule import rrulestr
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..forms import ImportedSeriesForm, SeriesForm, StepForm
from ..models import Series, SeriesRetime, Skip, Step, StepPart
from .scheduler import Occurrence, current, replan


class PlannerError(Exception):
    """A change that is not allowed, with a message that is safe to show."""


IMPORTED = "This event comes from Google Calendar: change it there."
LOCAL_FIELDS = {"priority", "draining", "color"}  # what you may change on an imported series


def _local_only(series: Series) -> None:
    """Google owns an imported series' time and occurrences (`google_sync`): refuse to change them here."""
    if series.imported:
        raise PlannerError(IMPORTED)


def save_series(form: SeriesForm | ImportedSeriesForm) -> Series:
    if form.instance.pk is not None and form.instance.imported and set(form.changed_data) - LOCAL_FIELDS:
        raise PlannerError(f"{IMPORTED} Only its priority, draining and colour are yours.")
    with transaction.atomic():
        series: Series = form.save()
        if series.kind == Series.Kind.SINGLE and "start" in form.changed_data:
            series.skips.all().delete()  # a move was from the old start
        replan()
    return series


def delete_series(series: Series) -> None:
    _local_only(series)
    with transaction.atomic():
        series.delete()
        replan()


def _started(step: Step) -> bool:
    """A step with finished work (done, or with a finished part): it keeps its place."""
    return step.done_at is not None or step.parts.filter(done_at__isnull=False).exists()


def _movable_from(steps: list[Step]) -> int:
    """The index of the first step that may be moved, or have something put in front of it: just after the last
    step with finished work."""
    last_started = max((i for i, step in enumerate(steps) if _started(step)), default=-1)
    return last_started + 1


def _renumber(steps: list[Step]) -> None:
    """Give the steps the places 1..N in this order. A step's place is unique within its series, so they first
    move out of the way."""
    offset = max((step.position for step in steps), default=0) + len(steps) + 1
    for number, step in enumerate(steps):
        Step.objects.filter(pk=step.pk).update(position=offset + number)
    for number, step in enumerate(steps, start=1):
        Step.objects.filter(pk=step.pk).update(position=number)
        step.position = number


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
        current = next((i for i, other in enumerate(steps) if other.pk == step.pk), None)
        if current is None:
            raise PlannerError("No such step.")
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
                _pinned_in_order_check(part, part.start, part.end)
            except PlannerError as error:
                raise PlannerError(
                    f"It is pinned at {_clock(part.start)}, which is out of order there: unpin it first."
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
                part.pinned = False
            if over:
                StepPart.objects.bulk_update(over, ["done_at", "pinned"])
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
            part.pinned = False
            part.save(update_fields=[*fields, "pinned"])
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
        step.parts.update(pinned=False)  # moving it unpins its parts
        replan()


def _clock(moment: datetime) -> str:
    local = timezone.localtime(moment)
    return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def _movable_check(part: StepPart) -> None:
    if part.done_at is not None or part.step.done_at is not None:
        raise PlannerError("Finished work can't be moved.")


def _pinned_in_order_check(part: StepPart, start: datetime, end: datetime) -> None:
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
                raise PlannerError(f"{what.capitalize()} {how} {_clock(other.end)}. Move it there or later.")
        elif end > other.start:
            raise PlannerError(
                f"{what.capitalize()} comes after it and is pinned at {_clock(other.start)}. End before that, or unpin it."
            )


def unpin_part(part: StepPart) -> None:
    """Let the planner place a part you pinned again."""
    with transaction.atomic():
        part = StepPart.objects.get(pk=part.pk)
        part.pinned = False
        part.save(update_fields=["pinned"])
        replan()


def set_part_time(part: StepPart, start: datetime) -> list[str]:
    """Put any unfinished part at `start` (its length kept) and keep it there, then re-plan around it. Pinned
    and finished work stays in order; what isn't pinned makes way, or has no room. Returns the titles of what it now
    overlaps (both stay: pinned time may overlap anything)."""
    start = _floor_minute(start)
    with transaction.atomic():
        part = StepPart.objects.select_related("step__series").get(pk=part.pk)
        _movable_check(part)
        length = part.length
        _pinned_in_order_check(part, start, start + length)
        part.start, part.end, part.pinned = start, start + length, True
        part.save(update_fields=["start", "end", "pinned"])
        replan()
    return _overlapping(start, start + length, exclude=part.step.series_id)


def _overlapping(start: datetime, end: datetime, exclude: int) -> list[str]:
    """Titles of what a placement now overlaps at [start, end) (both stay: you chose it). Nothing when it
    is itself suppressed there (a length-only change keeps its priority)."""
    _, result = current()
    if any(o.series.pk == exclude and o.suppressed and o.start == start for o in result.occurrences):
        return []
    return sorted(
        {
            o.series.title
            for o in result.occurrences
            if o.series.pk != exclude and not o.suppressed and not o.no_room and o.start < end and o.end > start
        }
    )


def _find_occurrence(series: Series, original: datetime) -> Occurrence:
    """`original` is where the occurrence was before any change (what the pages post)."""
    _, result = current()
    found = next((o for o in result.occurrences if o.series.pk == series.pk and (o.key or o.start) == original), None)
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
    _local_only(series)
    shown = _find_occurrence(series, original).start
    delta = {"hour": timedelta(hours=1), "tomorrow": timedelta(days=1), "week": timedelta(days=7)}.get(how)
    if delta is None:
        raise PlannerError("Postpone it by an hour, to tomorrow or to next week.")
    return move_occurrence(series, original, timezone.localtime(shown) + delta)


def skip_occurrence(series: Series, start: datetime) -> None:
    _local_only(series)
    _find_occurrence(series, start)
    with transaction.atomic():
        Skip.objects.update_or_create(series=series, original_start=start, defaults={"moved_to": None})
        replan()


def move_occurrence(series: Series, original: datetime, to: datetime) -> list[str]:
    """Hold one occurrence of a single or recurring series at `to` this once. It wins that time whatever the
    priority; returns the titles of what it overlaps there."""
    _local_only(series)
    to = _floor_minute(to)
    if series.kind == Series.Kind.CHAIN:
        raise PlannerError("The parts of a chain are moved one by one.")
    shown = _find_occurrence(series, original)
    natural = shown.moved_from or shown.start  # where the series puts it (its rule start, or its changed time)
    existing = Skip.objects.filter(series=series, original_start=original).first()
    if to == natural and shown.moved_from is None:
        raise PlannerError("That is where it already is.")
    if to == original and natural != original:
        raise PlannerError("The planner can't hold it at the time it was first planned: pick another minute.")
    with transaction.atomic():
        if to == natural and existing is not None:  # back to its own time: it is no longer placed by hand
            if existing.duration_minutes is None:
                existing.delete()
            else:
                existing.moved_to = original
                existing.save(update_fields=["moved_to"])
        else:
            Skip.objects.update_or_create(series=series, original_start=original, defaults={"moved_to": to})
        replan()
    return _overlapping(to, to + (shown.end - shown.start), exclude=series.pk)


MIN_RESIZE = 5  # minutes
MAX_RESIZE = 24 * 60


def _check_length(minutes: int) -> None:
    if minutes < MIN_RESIZE:
        raise PlannerError(f"An event can't be shorter than {MIN_RESIZE} minutes.")
    if minutes > MAX_RESIZE:
        raise PlannerError("An event can't be longer than a day.")


def resize_occurrence(series: Series, original: datetime, minutes: int) -> list[str]:
    """Make one occurrence of a single or recurring event last `minutes` (the rest of the series is left
    alone). It is then placed by hand, like a move. Returns the titles of what it overlaps."""
    _local_only(series)
    if series.kind == Series.Kind.CHAIN:
        raise PlannerError("The parts of a chain are resized one by one.")
    _check_length(minutes)
    shown = _find_occurrence(series, original)
    if minutes == shown.minutes:
        raise PlannerError("That is the length it already has.")
    with transaction.atomic():
        skip, _ = Skip.objects.get_or_create(series=series, original_start=original, defaults={"moved_to": original})
        skip.duration_minutes = None if minutes == shown.natural_minutes else minutes
        if skip.duration_minutes is None and skip.moved_to == original:
            skip.delete()  # back to its own time and length: nothing left to remember
        else:
            skip.save(update_fields=["duration_minutes"])
        replan()
    return _overlapping(shown.start, shown.start + timedelta(minutes=minutes), exclude=series.pk)


def resize_part(part: StepPart, minutes: int) -> list[str]:
    """Make an unfinished part last `minutes`. The step's work changes by the difference (so its other parts and
    the steps after it re-plan). Only a start time you set counts as placing it by hand: if it was held it stays
    held, otherwise the planner places it. Returns the titles of what it overlaps."""
    _check_length(minutes)
    with transaction.atomic():
        part = StepPart.objects.select_related("step__series").get(pk=part.pk)
        _movable_check(part)
        step = part.step
        old = round(part.length.total_seconds() / 60)
        if minutes == old:
            raise PlannerError("That is the length it already has.")
        finished = sum(round(p.length.total_seconds() / 60) for p in step.parts.filter(done_at__isnull=False))
        total = step.duration_minutes + minutes - old
        if total <= finished:
            raise PlannerError("The step can't be shorter than the work you already finished.")
        if step.splittable and minutes < min(step.min_part_minutes, total):
            raise PlannerError(f"Parts of this step can't be shorter than {step.min_part_minutes} minutes.")
        end = part.start + timedelta(minutes=minutes)
        if part.pinned and end > part.end:
            _pinned_in_order_check(part, part.start, end)
        step.duration_minutes = total
        step.save(update_fields=["duration_minutes"])
        part.end = end
        part.save(update_fields=["end"])  # its length changes; whether it is held stays as it was
        replan()
    if part.no_room and not part.pinned:
        return []  # it took no time there
    return _overlapping(part.start, part.end, exclude=step.series_id)


def place_part(part: StepPart, start: datetime, end: datetime) -> list[str]:
    """Put an unfinished part at exactly `start` until `end`, as one change (its step's work changes by the
    difference in length). Returns the titles of what it overlaps."""
    start, end = _floor_minute(start), _floor_minute(end)
    minutes = round((end - start).total_seconds() / 60)
    _check_length(minutes)
    with transaction.atomic():
        part = StepPart.objects.select_related("step__series").get(pk=part.pk)
        _movable_check(part)
        moved = part.start != start or part.no_room  # without room it has no time yet, only a place to be seen
        resized = minutes != round(part.length.total_seconds() / 60)
        if not moved and not resized:
            raise PlannerError("Nothing changed.")
        if moved:
            _pinned_in_order_check(part, start, end)
            part.start, part.end, part.pinned = start, start + part.length, True
            part.save(update_fields=["start", "end", "pinned"])  # first, so that re-planning keeps it as it is
        if resized:
            resize_part(part, minutes)
        else:
            replan()
    return _overlapping(start, end, exclude=part.step.series_id)


def place_occurrence(series: Series, original: datetime, start: datetime, end: datetime) -> list[str]:
    """Put one occurrence of a single or recurring event at exactly `start` until `end`, as one change."""
    _local_only(series)
    start, end = _floor_minute(start), _floor_minute(end)
    minutes = round((end - start).total_seconds() / 60)
    _check_length(minutes)
    shown = _find_occurrence(series, original)
    if start == shown.start and minutes == shown.minutes:
        raise PlannerError("Nothing changed.")
    overlaps: list[str] = []
    with transaction.atomic():
        if start != shown.start:
            overlaps = move_occurrence(series, original, start)
        if minutes != shown.minutes:
            overlaps = resize_occurrence(series, original, minutes)
    return overlaps


SCOPES = ("one", "following", "all")
MAX_SHIFT = timedelta(days=7)
_DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def _wall(moment: datetime) -> datetime:
    return timezone.localtime(moment).replace(tzinfo=None)


def _on_wall(moment: datetime) -> datetime:
    """A local wall-clock time as a moment."""
    return moment.replace(tzinfo=timezone.get_current_timezone()).astimezone(UTC)


def _shifted_rule(rule: str, days: int, clock_changes: bool) -> str:
    """The rule with its weekdays moved `days` later; refuses a rule that names days or times another way."""
    parts = dict(piece.split("=", 1) for piece in rule.split(";") if "=" in piece)
    freq = parts.get("FREQ", "")
    if clock_changes and {"BYHOUR", "BYMINUTE", "BYSECOND"} & parts.keys():
        raise PlannerError("The rule names the time of day: change the rule, or move the events one by one.")
    if not days:
        return rule
    if freq in ("WEEKLY", "DAILY") and {"BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYSETPOS"} & parts.keys():
        raise PlannerError("The rule names its days: change the rule, or move the events one by one.")
    if freq in ("MONTHLY", "YEARLY") and {"BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYSETPOS", "BYDAY"} & parts.keys():
        raise PlannerError("The rule names its days: change the rule, or move the events one by one.")
    if "BYDAY" in parts:
        if not all(re.fullmatch(r"[A-Z]{2}", day) and day in _DAYS for day in parts["BYDAY"].split(",")):
            raise PlannerError("The rule names its days: change the rule, or move the events one by one.")
        parts["BYDAY"] = ",".join(_DAYS[(_DAYS.index(day) + days) % 7] for day in parts["BYDAY"].split(","))
    return ";".join(f"{name}={value}" for name, value in parts.items())


def _is_first_occurrence(series: Series, key: datetime) -> bool:
    assert series.start is not None
    rule = rrulestr(series.rrule, dtstart=_wall(series.start))
    return rule.before(_wall(key), inc=False) is None


def retime(series: Series, key: datetime, start: datetime, end: datetime, scope: str) -> list[str]:
    """Put one occurrence of a recurring event at `start` until `end`, and with it (scope) `one`: only this one,
    `following`: this one and every later one, `all`: every one (the earlier ones are left alone by `following`).
    What you changed one by one (skipped, moved, resized) stays. Returns the titles of what it overlaps."""
    _local_only(series)
    if scope not in SCOPES:
        raise PlannerError("Change this event, this and the following ones, or all of them.")
    if scope == "one" or series.kind != Series.Kind.RECURRING:
        return place_occurrence(series, key, start, end)
    start, end = _floor_minute(start), _floor_minute(end)
    minutes = round((end - start).total_seconds() / 60)
    _check_length(minutes)
    shown = _find_occurrence(series, key)
    natural = shown.moved_from or shown.start
    later = SeriesRetime.objects.filter(series=series, effective_from__gt=key).exists()
    if start == natural and minutes == shown.natural_minutes and not later:
        raise PlannerError("Nothing changed.")
    delta = _wall(start) - _wall(key)
    if abs(delta) >= MAX_SHIFT:
        raise PlannerError("Move it by less than a week, or change the rule.")
    with transaction.atomic():
        Skip.objects.filter(series=series, original_start=key).delete()  # what you set by hand is replaced
        if scope == "following" and not _is_first_occurrence(series, key):
            shift = round(delta.total_seconds() / 60)
            SeriesRetime.objects.filter(series=series, effective_from__gte=key).delete()
            before = (
                SeriesRetime.objects.filter(series=series, effective_from__lt=key).order_by("effective_from").last()
            )
            current = (before.shift_minutes, before.duration_minutes) if before else (0, series.duration_minutes)
            if (shift, minutes) != current:
                SeriesRetime.objects.create(
                    series=series, effective_from=key, shift_minutes=shift, duration_minutes=minutes
                )
        else:
            _retime_all(series, delta, minutes, start, key)
        replan()
    return _overlapping(start, end, exclude=series.pk)


def retime_start(series: Series, key: datetime, start: datetime, scope: str) -> list[str]:
    """Like `retime`, keeping the length the occurrence has now (a drag to another time)."""
    _local_only(series)
    if scope == "one":
        return move_occurrence(series, key, start)
    shown = _find_occurrence(series, key)
    return retime(series, key, start, start + (shown.end - shown.start), scope)


def retime_length(series: Series, key: datetime, minutes: int, scope: str) -> list[str]:
    """Like `retime`, keeping the start the occurrence has now (a drag of its bottom edge)."""
    _local_only(series)
    if scope == "one":
        return resize_occurrence(series, key, minutes)
    shown = _find_occurrence(series, key)
    return retime(series, key, shown.start, shown.start + timedelta(minutes=minutes), scope)


def _retime_all(series: Series, delta: timedelta, minutes: int, start: datetime, key: datetime) -> None:
    assert series.start is not None
    days = (_wall(start).date() - _wall(key).date()).days
    series.rrule = _shifted_rule(series.rrule, days, delta % timedelta(days=1) != timedelta())
    series.start = _on_wall(_wall(series.start) + delta)
    if series.until is not None:
        series.until = _on_wall(_wall(series.until) + delta)
    series.duration_minutes = minutes
    series.save(update_fields=["rrule", "start", "until", "duration_minutes", "updated_at"])
    series.retimes.all().delete()
    kept = list(series.skips.all())
    series.skips.all().delete()  # their keys move with the series (deleted first: the new keys may collide)
    Skip.objects.bulk_create(
        Skip(
            series=series,
            original_start=_on_wall(_wall(skip.original_start) + delta),
            moved_to=_on_wall(_wall(skip.original_start) + delta)
            if skip.moved_to == skip.original_start
            else skip.moved_to,
            duration_minutes=skip.duration_minutes,
        )
        for skip in kept
    )


def remove_retime(retime: SeriesRetime) -> None:
    """Put the later occurrences back at the time the series gave them before this change."""
    _local_only(retime.series)
    with transaction.atomic():
        retime.delete()
        replan()


def restore_occurrence(skip: Skip) -> None:
    _local_only(skip.series)
    with transaction.atomic():
        skip.delete()
        replan()
