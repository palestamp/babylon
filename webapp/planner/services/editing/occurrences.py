"""Single occurrences of an event: found, changed this once, skipped, or put back.

`original` names an occurrence by the start its rule gives it (what the pages post, `Occurrence.key`)."""

from datetime import datetime

from django.db import transaction

from ...models import Series, Skip
from ..scheduler import Occurrence, Plan, occurrences_of, replan, settle
from .common import PlannerError, local_only


def find_occurrence(series: Series, original: datetime) -> Occurrence:
    found = next((o for o in occurrences_of(series) if o.key == original), None)
    if found is None:
        raise PlannerError("No such occurrence.")
    return found


def natural_start(shown: Occurrence) -> datetime:
    """Where the series puts an occurrence (its rule start, or its changed time), wherever you moved it."""
    return shown.moved_from or shown.start


def change_once(shown: Occurrence, start: datetime, minutes: int) -> Plan:
    """Hold an occurrence at `start` for `minutes`, this once, whatever the priority of what is there. Only what differs
    from its own time and length is remembered."""
    series, original, natural = shown.series, shown.key, natural_start(shown)
    assert original is not None  # (only a part of a chain has no key)
    if start == shown.start and minutes == shown.minutes:
        raise PlannerError("Nothing changed.")
    if start == original != natural:
        raise PlannerError("The planner can't hold it at the time it was first planned: pick another minute.")
    moved_to = original if start == natural else start
    length = None if minutes == shown.natural_minutes else minutes
    if moved_to == original and length is None:  # back to its own time and length: nothing left to remember
        Skip.objects.filter(series=series, original_start=original).delete()
    else:
        Skip.objects.update_or_create(
            series=series, original_start=original, defaults={"moved_to": moved_to, "duration_minutes": length}
        )
    return settle().plan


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
