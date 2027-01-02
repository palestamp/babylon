"""Single occurrences of an event or of a label's time: found, changed this once, skipped, or put back.

`original` names an occurrence by the start its rule gives it (what the pages post, `Occurrence.key`)."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction

from ...models import EventTime, EventTimeSkip, LabelTime, LabelTimeSkip, Series, Skip
from ..local_time import on_wall, wall
from ..scheduler import LabelOccurrence, Occurrence, Plan, label_occurrences_of, occurrences_of, replan, settle
from ..windows import on_day
from .common import PlannerError, local_only

type Timed = Series | EventTime | LabelTime  # what has occurrences you can change

GONE = "This event is no longer scheduled at that time."


def find_occurrence(timed: Timed, original: datetime) -> Occurrence | LabelOccurrence:
    known: Iterable[Occurrence | LabelOccurrence]
    if isinstance(timed, LabelTime):
        known = label_occurrences_of(timed)
    else:
        known = (o for o in occurrences_of(timed.series if isinstance(timed, EventTime) else timed) if o.timed == timed)
    found = next((o for o in known if o.key == original), None)
    if found is None:
        raise PlannerError(GONE)
    return found


def time_at(series: Series, original: datetime) -> Series | EventTime:
    """Which time of an event has the occurrence, for who only knows the event: the series for its own."""
    found = [o.timed for o in occurrences_of(series) if o.key == original]
    if not found:
        raise PlannerError(GONE)
    if len(found) > 1:  # (one of them was changed from there on)
        raise PlannerError("Two times of this event have an occurrence known by this start. Change it in the week.")
    return found[0]


def natural_start(shown: Occurrence | LabelOccurrence) -> datetime:
    """Where the series puts an occurrence (its rule start, or its changed time), wherever you moved it."""
    return shown.moved_from or shown.start


def check_apart(timed: Timed) -> None:
    """Two times of one event never overlap: it can't happen twice at once. Only where they lie by their rules counts,
    so you may still move one occurrence onto another."""
    if isinstance(timed, LabelTime):
        return  # (hours may)
    series = timed.series if isinstance(timed, EventTime) else timed
    if not EventTime.objects.filter(series=series).exists():
        return
    ends: dict[int | None, datetime] = {}  # of each time (None: the event's own), its latest end so far
    for o in sorted(occurrences_of(series), key=natural_start):
        start, mine = natural_start(o), o.time.pk if o.time is not None else None
        if any(end > start for pk, end in ends.items() if pk != mine):
            raise PlannerError(f"This overlaps another time of this event on {on_day(start)}.")
        ends[mine] = max(ends.get(mine, start), start + timedelta(minutes=o.natural_minutes))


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


def restore_occurrence(skip: Skip | EventTimeSkip | LabelTimeSkip) -> None:
    if isinstance(skip, Skip):
        local_only(skip.series)
    with transaction.atomic():
        skip.delete()
        if skip.moved_to is None:
            check_apart(skip.series if isinstance(skip, Skip) else skip.time)
        replan()


def keep_changes(given: Timed, before: Timed) -> None:
    """Another start, length or rule holds for all of a time, so its earlier "this and following" changes go. The
    occurrences you left out or moved stay as they are."""
    assert before.start is not None and given.start is not None
    given.retimes.all().delete()
    old, new = wall(before.start), wall(given.start)
    if given.rrule:
        shift_changes(given, timedelta(hours=new.hour - old.hour, minutes=new.minute - old.minute))
    else:
        given.skips.all().delete()  # a move was from the old start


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
