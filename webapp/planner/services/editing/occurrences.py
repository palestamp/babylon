"""Single occurrences of an event or of a label's time: found, changed this once, skipped, or put back.

`original` names an occurrence by the start its rule gives it (what the pages post, `Occurrence.key`)."""

from datetime import datetime, timedelta
from typing import Any

from django.db import transaction

from ...models import LabelTime, LabelTimeSkip, Series, Skip
from ..local_time import on_wall, wall
from ..scheduler import LabelOccurrence, Occurrence, Plan, label_occurrences_of, occurrences_of, replan, settle
from .common import PlannerError, local_only

type Timed = Series | LabelTime  # what has occurrences you can change


def find_occurrence(timed: Timed, original: datetime) -> Occurrence | LabelOccurrence:
    known = label_occurrences_of(timed) if isinstance(timed, LabelTime) else occurrences_of(timed)
    found = next((o for o in known if o.key == original), None)
    if found is None:
        raise PlannerError("This event is no longer scheduled at that time.")
    return found


def natural_start(shown: Occurrence | LabelOccurrence) -> datetime:
    """Where the series puts an occurrence (its rule start, or its changed time), wherever you moved it."""
    return shown.moved_from or shown.start


def change_once(timed: Timed, shown: Occurrence | LabelOccurrence, start: datetime, minutes: int) -> Plan:
    """Hold an occurrence at `start` for `minutes`, this once, whatever the priority of what is there. Only what differs
    from its own time and length is remembered."""
    original, natural = shown.key, natural_start(shown)
    assert original is not None  # (only a part of a chain has no key)
    if start == shown.start and minutes == shown.minutes:
        raise PlannerError("Nothing changed.")
    if start == original != natural:
        raise PlannerError(
            "This exact time isn't available because all events in the series have moved since. Choose a minute earlier or later."
        )
    moved_to = original if start == natural else start
    length = None if minutes == shown.natural_minutes else minutes
    if moved_to == original and length is None:  # back to its own time and length: nothing left to remember
        timed.skips.filter(original_start=original).delete()
    else:
        timed.skips.update_or_create(
            original_start=original, defaults={"moved_to": moved_to, "duration_minutes": length}
        )
    return settle().plan


def skip_occurrence(timed: Timed, start: datetime) -> None:
    local_only(timed)
    find_occurrence(timed, start)
    with transaction.atomic():
        timed.skips.update_or_create(original_start=start, defaults={"moved_to": None})
        replan()


def restore_occurrence(skip: Skip | LabelTimeSkip) -> None:
    if isinstance(skip, Skip):
        local_only(skip.series)
    with transaction.atomic():
        skip.delete()
        replan()


def shift_changes(timed: Timed, delta: timedelta) -> None:
    """Keep what you changed one by one when the rule gives every start `delta` later: a change is known by that start."""
    changes: Any = timed.skips  # (of either kind)
    kept = list(changes.all())
    changes.all().delete()  # first: the new starts may collide
    for change in kept:
        start = on_wall(wall(change.original_start) + delta)
        if change.moved_to == change.original_start:
            change.moved_to = start
        change.pk, change.original_start = None, start
    changes.bulk_create(kept)
