"""The occurrences of single and recurring series: where their rule puts them, and how you changed them."""

import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo

from dateutil.rrule import rrulestr

from .problem import Kind, OccurrenceChange, Retime, SeriesSpec
from .timeline import local_naive

logger = logging.getLogger(__name__)


def occurrence_starts(series: SeriesSpec, lo: datetime, hi: datetime, tz: tzinfo) -> Iterator[datetime]:
    """Starts (UTC) of a single or recurring series whose occurrence overlaps [lo, hi]."""
    assert series.start is not None
    length = timedelta(minutes=series.duration_minutes or 0)
    if series.until is not None:
        hi = min(hi, series.until)
    if series.kind == Kind.SINGLE or not series.rrule:
        candidates: Iterable[datetime] = [series.start.astimezone(UTC)]
    else:
        # Expand in local wall-clock time so an occurrence keeps its hour across daylight saving changes.
        try:
            rule = rrulestr(series.rrule, dtstart=local_naive(series.start, tz))
        except ValueError, TypeError:
            logger.warning("series %s has an invalid recurrence rule %r", series.id, series.rrule)
            return
        naive = rule.between(local_naive(lo - length, tz), local_naive(hi, tz), inc=True)
        candidates = (moment.replace(tzinfo=tz).astimezone(UTC) for moment in naive)
    for start in candidates:
        if start + length > lo and start <= hi:
            yield start


@dataclass(frozen=True)
class Slot:
    """One occurrence of a single or recurring series: `key` is the start its rule gives, `start` where the
    series' time changes ("this and following") put it, `length` how long it lasts there."""

    key: datetime
    start: datetime
    length: timedelta
    why: str = ""  # what its series says of it


def retimed(series: SeriesSpec, key: datetime, retimes: Iterable[Retime], tz: tzinfo) -> Slot:
    """Where the occurrence with rule start `key` is, given the series' changes of time from some occurrence on."""
    applying = (r for r in retimes if r.effective_from <= key)
    latest = max(applying, key=lambda r: r.effective_from, default=None)
    if latest is None:
        return Slot(key, key, timedelta(minutes=series.duration_minutes or 0))
    moved = local_naive(key, tz) + timedelta(minutes=latest.shift_minutes)
    return Slot(key, moved.replace(tzinfo=tz).astimezone(UTC), timedelta(minutes=latest.duration_minutes))


def slots(
    series: SeriesSpec,
    lo: datetime,
    hi: datetime,
    tz: tzinfo,
    retimes: Iterable[Retime],
    changes: Iterable[OccurrenceChange] = (),
) -> Iterator[Slot]:
    """The occurrences of a single or recurring series that overlap [lo, hi], where they are planned: also those that
    only do because you moved them there. The times of a busy series are as they are."""
    if series.kind == Kind.BUSY:
        for given in series.times:
            if given.end > lo and given.start <= hi:
                yield Slot(given.start, given.start, given.end - given.start, given.why)
        return
    seen = set()
    for slot in _by_the_rule(series, lo, hi, tz, retimes):
        seen.add(slot.key)
        yield slot
    for change in changes:
        key, moved_to = change.original_start.astimezone(UTC), change.moved_to
        if change.series_id != series.id or moved_to is None or key in seen or not is_moved(change, key):
            continue
        if key not in occurrence_starts(series, key, key, tz):
            continue  # its rule doesn't give this start any more
        slot = retimed(series, key, [r for r in retimes if r.series_id == series.id], tz)
        if moved_to + occurrence_length(slot, change) > lo and moved_to <= hi:
            yield slot


def _by_the_rule(
    series: SeriesSpec, lo: datetime, hi: datetime, tz: tzinfo, retimes: Iterable[Retime]
) -> Iterator[Slot]:
    mine = [r for r in retimes if r.series_id == series.id]
    # a change of time can put an occurrence a few days from its key and make it longer
    shift = max((abs(r.shift_minutes) for r in mine), default=0)
    reach = timedelta(minutes=shift + max((r.duration_minutes for r in mine), default=0))
    for key in occurrence_starts(series, lo - reach, hi + reach, tz):
        slot = retimed(series, key, mine, tz)
        if slot.start + slot.length > lo and slot.start <= hi:
            yield slot


def is_moved(change: OccurrenceChange, original: datetime) -> bool:
    """You placed it at another time (a change that only resizes it leaves it to the planner)."""
    return change.moved_to is not None and change.moved_to != original


def occurrence_length(slot: Slot, change: OccurrenceChange | None) -> timedelta:
    """How long one occurrence lasts: what its series gives it, unless you resized this one."""
    if change is not None and change.duration_minutes:
        return timedelta(minutes=change.duration_minutes)
    return slot.length
