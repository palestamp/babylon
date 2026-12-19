"""Single occurrences of an event: moved, resized, skipped, or put back.

`original` names an occurrence by the start its rule gives it (what the pages post, `Occurrence.key`)."""

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from ...models import Series, Skip
from ...solver import in_minutes
from ..local_time import floor_minute
from ..scheduler import Occurrence, occurrences_of, replan, settle
from .common import POSTPONE_HOW, PlannerError, check_length, local_only, overlapping


def find_occurrence(series: Series, original: datetime) -> Occurrence:
    found = next((o for o in occurrences_of(series) if o.key == original), None)
    if found is None:
        raise PlannerError("No such occurrence.")
    return found


def natural_start(shown: Occurrence) -> datetime:
    """Where the series puts an occurrence (its rule start, or its changed time), wherever you moved it."""
    return shown.moved_from or shown.start


def _change(shown: Occurrence, start: datetime, minutes: int) -> list[str]:
    """Hold an occurrence at `start` for `minutes`, this once, whatever the priority of what is there. Only what differs
    from its own time and length is remembered. Returns the titles of what it overlaps."""
    series, original, natural = shown.series, shown.key, natural_start(shown)
    assert original is not None  # (only a part of a chain has no key)
    if start == original != natural:
        raise PlannerError("The planner can't hold it at the time it was first planned: pick another minute.")
    moved_to = original if start == natural else start
    length = None if minutes == shown.natural_minutes else minutes
    with transaction.atomic():
        if moved_to == original and length is None:  # back to its own time and length: nothing left to remember
            Skip.objects.filter(series=series, original_start=original).delete()
        else:
            Skip.objects.update_or_create(
                series=series, original_start=original, defaults={"moved_to": moved_to, "duration_minutes": length}
            )
        plan = settle().plan
    return overlapping(plan, start, start + timedelta(minutes=minutes), exclude=series.pk)


def _not_a_chain(series: Series, what: str) -> None:
    if series.kind == Series.Kind.CHAIN:
        raise PlannerError(f"The parts of a chain are {what} one by one.")


def move_occurrence(series: Series, original: datetime, to: datetime) -> list[str]:
    """Hold one occurrence of a single or recurring series at `to` this once. Returns the titles of what it overlaps."""
    local_only(series)
    _not_a_chain(series, "moved")
    to, shown = floor_minute(to), find_occurrence(series, original)
    if to == shown.start and shown.moved_from is None:
        raise PlannerError("That is where it already is.")
    return _change(shown, to, shown.minutes)


def resize_occurrence(series: Series, original: datetime, minutes: int) -> list[str]:
    """Make one occurrence of a single or recurring event last `minutes` (the rest of the series is left alone).
    Returns the titles of what it overlaps."""
    local_only(series)
    _not_a_chain(series, "resized")
    check_length(minutes)
    shown = find_occurrence(series, original)
    if minutes == shown.minutes:
        raise PlannerError("That is the length it already has.")
    return _change(shown, shown.start, minutes)


def place_occurrence(series: Series, original: datetime, start: datetime, end: datetime) -> list[str]:
    """Put one occurrence of a single or recurring event at exactly `start` until `end`, as one change."""
    local_only(series)
    _not_a_chain(series, "moved")
    start, end = floor_minute(start), floor_minute(end)
    minutes = in_minutes(end - start)
    check_length(minutes)
    shown = find_occurrence(series, original)
    if start == shown.start and minutes == shown.minutes:
        raise PlannerError("Nothing changed.")
    return _change(shown, start, minutes)


def postpone_occurrence(series: Series, original: datetime, how: str) -> list[str]:
    """Move one occurrence of a recurring or single event later by an hour, a day or a week (same time of day)."""
    local_only(series)
    _not_a_chain(series, "moved")
    delta = {"hour": timedelta(hours=1), "tomorrow": timedelta(days=1), "week": timedelta(days=7)}.get(how)
    if delta is None:
        raise PlannerError(POSTPONE_HOW)
    shown = find_occurrence(series, original)
    return move_occurrence(series, original, timezone.localtime(shown.start) + delta)


def skip_occurrence(series: Series, start: datetime) -> None:
    local_only(series)
    find_occurrence(series, start)
    with transaction.atomic():
        Skip.objects.update_or_create(series=series, original_start=start, defaults={"moved_to": None})
        replan()


def restore_occurrence(skip: Skip) -> None:
    local_only(skip.series)
    with transaction.atomic():
        skip.delete()
        replan()
