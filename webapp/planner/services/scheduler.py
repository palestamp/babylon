"""Places every event on the calendar by priority.

`plan()` is a pure function over loaded rows (no queries, nothing written): series are served in order of
priority, each taking the time it needs.

* A single or recurring occurrence that collides with something of higher priority is *suppressed*: it
  stays on the list but takes no time.
* A chain step goes to the earliest free slot inside its chain's weekdays and daily window, after the
  previous step. Steps are never skipped or reordered, so moving one moves the whole tail.

`replan()` runs `plan()` over the database and stores the new step times. Call it after every change.
"""

import logging
import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta, tzinfo

from dateutil.rrule import rrulestr
from django.db import transaction
from django.utils import timezone

from ..models import Series, Skip, Step

logger = logging.getLogger(__name__)

DEFAULT_HORIZON = timedelta(days=365)
LOOKBACK = timedelta(days=30)  # past occurrences kept for display
SLOT_SECONDS = 300  # step starts are rounded up to 5 minutes


@dataclass(frozen=True)
class Occurrence:
    series: Series
    start: datetime
    end: datetime
    suppressed: bool = False
    step: Step | None = None


@dataclass(frozen=True)
class Placement:
    start: datetime | None
    end: datetime | None
    unplaceable: bool = False


@dataclass
class Plan:
    occurrences: list[Occurrence] = field(default_factory=list)  # by start; chain steps included
    placements: dict[int, Placement] = field(default_factory=dict)  # step pk -> where it went
    unplaceable: list[Step] = field(default_factory=list)  # steps that fit nowhere within the horizon


@dataclass
class Snapshot:
    series: list[Series]
    steps: list[Step]
    skips: list[Skip]


class _Busy:
    """Disjoint intervals already taken, sorted by start (so also by end)."""

    def __init__(self) -> None:
        self.starts: list[datetime] = []
        self.ends: list[datetime] = []

    def add(self, start: datetime, end: datetime) -> None:
        index = bisect_right(self.starts, start)
        self.starts.insert(index, start)
        self.ends.insert(index, end)

    def conflict_end(self, start: datetime, end: datetime) -> datetime | None:
        """End of the first taken interval overlapping [start, end), else None."""
        index = bisect_right(self.ends, start)
        if index < len(self.starts) and self.starts[index] < end:
            return self.ends[index]
        return None


def _local_naive(moment: datetime, tz: tzinfo) -> datetime:
    return moment.astimezone(tz).replace(tzinfo=None)


def _ceil(moment: datetime) -> datetime:
    """Round up to the next slot boundary."""
    seconds = math.ceil(moment.timestamp() / SLOT_SECONDS) * SLOT_SECONDS
    return datetime.fromtimestamp(seconds, UTC)


def _occurrence_starts(series: Series, lo: datetime, hi: datetime, tz: tzinfo) -> Iterator[datetime]:
    """Starts (UTC) of a single or recurring series whose occurrence overlaps [lo, hi]."""
    assert series.start is not None
    length = timedelta(minutes=series.duration_minutes or 0)
    if series.until is not None:
        hi = min(hi, series.until)
    if series.kind == Series.Kind.SINGLE or not series.rrule:
        candidates: Iterable[datetime] = [series.start.astimezone(UTC)]
    else:
        # Expand in local wall-clock time so an occurrence keeps its hour across daylight saving changes.
        try:
            rule = rrulestr(series.rrule, dtstart=_local_naive(series.start, tz))
        except ValueError, TypeError:
            logger.warning("series %s has an invalid recurrence rule %r", series.pk, series.rrule)
            return
        naive = rule.between(_local_naive(lo - length, tz), _local_naive(hi, tz), inc=True)
        candidates = (moment.replace(tzinfo=tz).astimezone(UTC) for moment in naive)
    for start in candidates:
        if start + length > lo and start <= hi:
            yield start


def _find_slot(
    busy: _Busy, series: Series, earliest: datetime, length: timedelta, last: datetime, tz: tzinfo
) -> datetime | None:
    """The first start at or after `earliest` where `length` fits in a free gap of the chain's windows."""
    allowed = set(series.allowed_weekdays)
    day = earliest.astimezone(tz).date()
    last_day = last.astimezone(tz).date()
    while day <= last_day:
        if str(day.weekday()) in allowed:
            opens = datetime.combine(day, series.window_start or time.min, tzinfo=tz).astimezone(UTC)
            if series.window_end:
                closes = datetime.combine(day, series.window_end, tzinfo=tz).astimezone(UTC)
            else:
                closes = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
            cursor = max(earliest, opens)
            while cursor + length <= closes:
                conflict_end = busy.conflict_end(cursor, cursor + length)
                if conflict_end is None:
                    return cursor
                cursor = conflict_end
        day += timedelta(days=1)
    return None


def _place_chain(
    series: Series, steps: list[Step], busy: _Busy, now: datetime, last: datetime, tz: tzinfo, result: Plan
) -> None:
    gap = timedelta(minutes=series.min_gap_minutes)
    previous_end: datetime | None = None
    failed = False
    for step in sorted(steps, key=lambda s: s.position):
        if failed:
            result.placements[step.pk] = Placement(None, None, unplaceable=True)
            result.unplaceable.append(step)
            continue
        if step.done_at is not None:
            # A finished step keeps the time it had; it only takes it if nothing of higher priority has it.
            if step.start is None or step.end is None:
                result.placements[step.pk] = Placement(None, None)
                continue
            if busy.conflict_end(step.start, step.end) is None:
                busy.add(step.start, step.end)
            result.placements[step.pk] = Placement(step.start, step.end)
            result.occurrences.append(Occurrence(series, step.start, step.end, step=step))
            previous_end = step.end
            continue
        earliest = max(now, series.not_before or now, step.pinned_not_before or now)
        if previous_end is not None:
            earliest = max(earliest, previous_end + gap)
        start = _find_slot(busy, series, _ceil(earliest), step.length, last, tz)
        if start is None:
            failed = True
            result.placements[step.pk] = Placement(None, None, unplaceable=True)
            result.unplaceable.append(step)
            continue
        end = start + step.length
        busy.add(start, end)
        previous_end = end
        result.placements[step.pk] = Placement(start, end)
        result.occurrences.append(Occurrence(series, start, end, step=step))


def plan(
    series_list: Iterable[Series],
    steps: Iterable[Step],
    skips: Iterable[Skip],
    now: datetime,
    horizon: timedelta = DEFAULT_HORIZON,
) -> Plan:
    tz = timezone.get_current_timezone()
    lo, hi = now - LOOKBACK, now + horizon
    skipped = {(skip.series_id, skip.original_start) for skip in skips}
    steps_by_series: dict[int, list[Step]] = defaultdict(list)
    for step in steps:
        steps_by_series[step.series_id].append(step)

    busy = _Busy()
    result = Plan()
    for series in sorted(series_list, key=lambda s: (-s.priority, s.created_at, s.pk)):
        if series.kind == Series.Kind.CHAIN:
            _place_chain(series, steps_by_series[series.pk], busy, now, hi, tz, result)
            continue
        length = timedelta(minutes=series.duration_minutes or 0)
        for start in _occurrence_starts(series, lo, hi, tz):
            if (series.pk, start) in skipped:
                continue
            end = start + length
            suppressed = busy.conflict_end(start, end) is not None
            if not suppressed:
                busy.add(start, end)
            result.occurrences.append(Occurrence(series, start, end, suppressed=suppressed))
    result.occurrences.sort(key=lambda occurrence: occurrence.start)
    return result


def load() -> Snapshot:
    return Snapshot(list(Series.objects.all()), list(Step.objects.all()), list(Skip.objects.all()))


def current(now: datetime | None = None) -> tuple[Snapshot, Plan]:
    """The plan for what is stored now, without saving it (for pages)."""
    snapshot = load()
    return snapshot, plan(snapshot.series, snapshot.steps, snapshot.skips, now or timezone.now())


def replan(now: datetime | None = None) -> list[Step]:
    """Re-place everything and save the steps whose time changed; returns those steps."""
    with transaction.atomic():
        snapshot, result = current(now)
        changed: list[Step] = []
        for step in snapshot.steps:
            placement = result.placements.get(step.pk)
            if placement is None:
                continue
            if (step.start, step.end, step.unplaceable) != (placement.start, placement.end, placement.unplaceable):
                step.start, step.end, step.unplaceable = placement.start, placement.end, placement.unplaceable
                changed.append(step)
        if changed:
            Step.objects.bulk_update(changed, ["start", "end", "unplaceable"])
    return changed
