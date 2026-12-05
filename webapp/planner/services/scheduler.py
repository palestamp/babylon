"""Places every event on the calendar by priority.

`plan()` is a pure function over loaded rows (no queries, nothing written): series are served in order of
priority, each taking the time it needs.

* A single or recurring occurrence that collides with something of higher priority is *suppressed*: it
  stays on the list but takes no time.
* A chain step goes to the earliest free slot inside its chain's weekdays and daily window, after the
  previous step. Steps are never skipped or reordered, so moving one moves the whole tail.
* A step marked splittable may instead be cut into parts that fill several gaps, when that finishes it
  sooner than the earliest single slot.
* Finished work is history: it keeps its time (and counts for rest and the day's budget) whatever happens
  around it. A part that is being done right now keeps its time too; one that was missed is placed again.
* Deadlines come before priority (`_meet_deadlines`): a chain that would miss one is served ahead of the
  chains in its way, if that leaves fewer steps late.

`replan()` runs `plan()` over the database and stores the new step times. Call it after every change.
"""

import logging
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from dateutil.rrule import rrulestr
from django.db import transaction
from django.utils import timezone

from ..models import Series, SeriesRetime, Skip, Step, StepPart
from . import config

logger = logging.getLogger(__name__)

DEFAULT_HORIZON = timedelta(days=365)
LOOKBACK = timedelta(days=30)  # past occurrences kept for display
SLOT_SECONDS = 300  # step starts are rounded up to 5 minutes
MAX_PARTS = 8  # a step is never cut into more pieces than this
FULL_BLOCK = timedelta(hours=2)  # the most one block of effort earns rest for, whatever the block limit
MAX_SPREAD_DAYS = 400  # how far ahead the daily pace of a spread chain looks
MAX_TRIES = 40  # orders tried when a deadline would be missed (each is one full plan)


@dataclass(frozen=True)
class Limits:
    """The energy economy of draining activities: how long one block of work may be, how much a day holds
    (both for chain steps the planner places), and the rest a block earns before the next draining one."""

    block: timedelta | None = None  # the longest single block
    daily: timedelta | None = None  # the most in one local day
    rest_per_hour: int = 0  # minutes of rest earned per hour of effort
    full_block: timedelta = FULL_BLOCK  # the most effort that earns rest when there is no block limit
    tries: int = MAX_TRIES  # chain orders tried when a deadline would be missed
    freeze: timedelta = timedelta()  # parts starting within this of now keep their time (0: off)

    def rest_for(self, length: timedelta) -> timedelta:
        """Rest after a draining block of `length`. Nothing drains more than a full block, so a long fixed
        event (Work) counts as at most `block` (`FULL_BLOCK` when the block limit is off). Rounded up to the
        5-minute grid."""
        if self.rest_per_hour <= 0:
            return timedelta()
        effort = min(length, self.block or self.full_block)
        slots = math.ceil(effort.total_seconds() / 60 * self.rest_per_hour / 60 / (SLOT_SECONDS / 60))
        return timedelta(seconds=slots * SLOT_SECONDS)


NO_LIMITS = Limits()


@dataclass(frozen=True)
class Occurrence:
    series: Series
    start: datetime
    end: datetime
    suppressed: bool = False
    step: Step | None = None
    part: int = 1  # of a step: 1-based number of this part...
    parts: int = 1  # ...out of this many
    late: bool = False  # a step that ends after its deadline
    done: bool = False  # a finished part
    moved_from: datetime | None = None  # a recurring occurrence held at another time this once: where it was
    key: datetime | None = None  # a single or recurring occurrence: the start its rule gives (what pages post)
    natural_minutes: int = 0  # ...and the length it has unless you resized this one
    skip_pk: int | None = None  # the stored change behind that, to undo it
    part_pk: int | None = None  # the stored part of a step this is, if it has one
    committed: bool = False  # you committed to this part
    why: str = ""  # why this part is where it is

    @property
    def length_text(self) -> str:
        """The length for people: "4 h 35 min"."""
        return hm(self.end - self.start)

    @property
    def minutes(self) -> int:
        """Length in minutes."""
        return round((self.end - self.start).total_seconds() / 60)

    @property
    def manual(self) -> bool:
        """You placed it yourself (a held part, or an occurrence moved by hand): automatic planning leaves it."""
        return not self.done and (self.committed or self.moved_from is not None)


@dataclass(frozen=True)
class PartPlan:
    start: datetime
    end: datetime
    done: bool = False
    pk: int | None = None  # the stored part this one reuses, if any
    committed: bool = False  # you committed to doing it at this time
    why: str = ""  # why it is where it is
    late: bool = False  # ends after the step's deadline (a split step is late only on its later parts)


@dataclass(frozen=True)
class Placement:
    start: datetime | None  # first part's start
    end: datetime | None  # last part's end
    unplaceable: bool = False
    parts: tuple[PartPlan, ...] = ()
    late: bool = False
    reason: str = ""  # why it is unplaceable, when that is more than "no free slot"


@dataclass
class Plan:
    occurrences: list[Occurrence] = field(default_factory=list)  # by start; chain steps included
    placements: dict[int, Placement] = field(default_factory=dict)  # step pk -> where it went
    unplaceable: list[Step] = field(default_factory=list)  # steps that fit nowhere within the horizon
    late: list[Step] = field(default_factory=list)  # steps placed after their deadline
    waiting_for: dict[int, list[int]] = field(default_factory=dict)  # chain id -> the chains it waits for
    limits: Limits = NO_LIMITS  # what the plan was made with (the pages show the daily budget)
    capacity: dict[int, tuple[timedelta, timedelta]] = field(
        default_factory=dict
    )  # chain -> (work left, free time) before its deadline
    notes: dict[int, list[str]] = field(default_factory=dict)  # chain -> why it is late, and what was tried


@dataclass
class Snapshot:
    series: list[Series]
    steps: list[Step]
    skips: list[Skip]
    parts: list[StepPart]
    dependencies: list[tuple[int, int]]  # (chain, chain it waits for)
    retimes: list[SeriesRetime] = field(default_factory=list)


class _Busy:
    """Disjoint intervals already taken, sorted by start (so also by end)."""

    def __init__(self, tz: tzinfo | None = None) -> None:
        self.tz = tz or timezone.get_current_timezone()
        self.starts: list[datetime] = []
        self.ends: list[datetime] = []
        self.draining: list[bool] = []  # whether the interval begins with a draining block
        self.rests: list[timedelta] = []  # the rest a draining interval earns after it
        self.labels: list[str] = []  # what holds each interval (a series title), for explaining a placement
        self.daily: dict[date, timedelta] = {}  # draining chain work already placed, per local day
        self._rested: _Busy | None = None
        self._draining_starts: list[datetime] | None = None

    def add(
        self, start: datetime, end: datetime, draining: bool = False, rest: timedelta = timedelta(), label: str = ""
    ) -> None:
        index = bisect_right(self.starts, start)
        self.labels.insert(index, label)
        self.starts.insert(index, start)
        self.ends.insert(index, end)
        self.draining.insert(index, draining)
        self.rests.insert(index, rest if draining else timedelta())
        self._rested = None
        self._draining_starts = None

    def charge(self, start: datetime, end: datetime) -> None:
        """Count [start, end) as draining work on the local day(s) it falls on."""
        cursor = start
        while cursor < end:
            day = cursor.astimezone(self.tz).date()
            midnight = datetime.combine(day + timedelta(days=1), time.min, tzinfo=self.tz).astimezone(UTC)
            piece_end = min(end, midnight)
            self.daily[day] = self.daily.get(day, timedelta()) + (piece_end - cursor)
            cursor = piece_end

    def room(self, day: date, limit: timedelta | None) -> timedelta | None:
        """How much more draining work fits on `day` under the daily `limit` (None: no limit)."""
        if limit is None:
            return None
        return max(timedelta(), limit - self.daily.get(day, timedelta()))

    def rested(self) -> _Busy:
        """A copy where every draining interval is widened, on its right only, by the rest it earns (overlaps
        merged). A draining block must start outside it."""
        if not any(rest > timedelta() for rest in self.rests):
            return self
        if self._rested is not None:
            return self._rested
        spans = sorted(
            (start, end + rest, draining)
            for start, end, draining, rest in zip(self.starts, self.ends, self.draining, self.rests, strict=True)
        )
        merged: list[list[Any]] = []
        for start, end, draining in spans:
            if merged and start < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end, draining])
        wider = _Busy(self.tz)
        wider.starts = [span[0] for span in merged]
        wider.ends = [span[1] for span in merged]
        wider.draining = [bool(span[2]) for span in merged]
        wider.rests = [timedelta()] * len(merged)
        wider.labels = [""] * len(merged)
        self._rested = wider
        return wider

    def conflict_end(self, start: datetime, end: datetime) -> datetime | None:
        """End of the first taken interval overlapping [start, end), else None."""
        index = bisect_right(self.ends, start)
        if index < len(self.starts) and self.starts[index] < end:
            return self.ends[index]
        return None

    def conflict_label(self, start: datetime, end: datetime) -> str:
        """What holds the first taken interval overlapping [start, end) (a series title), if known."""
        index = bisect_right(self.ends, start)
        return self.labels[index] if index < len(self.starts) and self.starts[index] < end else ""

    def next_draining(self, moment: datetime) -> datetime | None:
        """Start of the first draining interval that begins at or after `moment`."""
        if self._draining_starts is None:
            self._draining_starts = [
                start for start, draining in zip(self.starts, self.draining, strict=True) if draining
            ]
        index = bisect_left(self._draining_starts, moment)
        return self._draining_starts[index] if index < len(self._draining_starts) else None

    def last_before(self, moment: datetime) -> tuple[datetime, datetime, str] | None:
        """The last interval that ended at or before `moment`."""
        index = bisect_right(self.ends, moment) - 1
        return (self.starts[index], self.ends[index], self.labels[index]) if index >= 0 else None

    def holder_at(self, moment: datetime) -> tuple[datetime, datetime, str] | None:
        """The interval that covers `moment` (start, end, what holds it), if any."""
        index = bisect_right(self.ends, moment)
        if index < len(self.starts) and self.starts[index] <= moment:
            return self.starts[index], self.ends[index], self.labels[index]
        return None

    def next_overlap(self, after: datetime) -> tuple[datetime, datetime, bool] | None:
        """The first taken interval that ends after `after`, and whether it begins with a draining block."""
        index = bisect_right(self.ends, after)
        if index < len(self.starts):
            return self.starts[index], self.ends[index], self.draining[index]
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


@dataclass(frozen=True)
class Slot:
    """One occurrence of a single or recurring series: `key` is the start its rule gives, `start` where the
    series' time changes ("this and following") put it, `length` how long it lasts there."""

    key: datetime
    start: datetime
    length: timedelta


def retimed(series: Series, key: datetime, retimes: Iterable[SeriesRetime], tz: tzinfo) -> Slot:
    """Where the occurrence with rule start `key` is, given the changes of time from some occurrence on."""
    applying = [r for r in retimes if r.series_id == series.pk and r.effective_from <= key]
    if not applying:
        return Slot(key, key, timedelta(minutes=series.duration_minutes or 0))
    latest = max(applying, key=lambda r: r.effective_from)
    moved = _local_naive(key, tz) + timedelta(minutes=latest.shift_minutes)
    return Slot(key, moved.replace(tzinfo=tz).astimezone(UTC), timedelta(minutes=latest.duration_minutes))


def _slots(series: Series, lo: datetime, hi: datetime, tz: tzinfo, retimes: Iterable[SeriesRetime]) -> Iterator[Slot]:
    """The occurrences of a single or recurring series that overlap [lo, hi], where they are planned."""
    mine = [r for r in retimes if r.series_id == series.pk]
    if not mine:
        for key in _occurrence_starts(series, lo, hi, tz):
            yield retimed(series, key, mine, tz)
        return
    # a change of time can put an occurrence a few days from its key and make it longer
    reach = timedelta(minutes=max(abs(r.shift_minutes) for r in mine) + max(r.duration_minutes for r in mine))
    for key in _occurrence_starts(series, lo - reach, hi + reach, tz):
        slot = retimed(series, key, mine, tz)
        if slot.start + slot.length > lo and slot.start <= hi:
            yield slot


def _gaps(
    busy: _Busy, series: Series, earliest: datetime, last: datetime, tz: tzinfo, rest_aware: bool = False
) -> Iterator[tuple[datetime, datetime, datetime | None]]:
    """Free intervals, in order, inside the chain's allowed weekdays and daily window, and where the next
    draining block begins after each (so a draining step leaves its rest before it, even across a short
    event or the end of the window); None unless `rest_aware`."""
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
            while cursor < closes:
                taken = busy.next_overlap(cursor)
                if taken is None or taken[0] >= closes:
                    yield cursor, closes, busy.next_draining(closes) if rest_aware else None
                    break
                if taken[0] > cursor:
                    yield cursor, taken[0], busy.next_draining(taken[0]) if rest_aware else None
                cursor = taken[1]
        day += timedelta(days=1)


def _day(moment: datetime, tz: tzinfo) -> date:
    return moment.astimezone(tz).date()


def _find_slot(
    busy: _Busy,
    series: Series,
    earliest: datetime,
    length: timedelta,
    last: datetime,
    tz: tzinfo,
    room: Callable[[date], timedelta | None] | None = None,
    rest_for: Callable[[timedelta], timedelta] | None = None,
    day_ok: Callable[[date], bool] | None = None,
) -> datetime | None:
    """The first start at or after `earliest` where `length` fits in one free gap (and in the day's room).

    `rest_for` (draining steps) is the rest the block earns: it must be over before the next draining block.
    `day_ok` says whether the step may start on a day at all (a chain that is spread over its deadline)."""
    for start, end, next_draining in _gaps(busy, series, earliest, last, tz, rest_for is not None):
        if day_ok is not None and not day_ok(_day(start, tz)):
            continue
        if end - start < length:
            continue
        if rest_for is not None and next_draining is not None and start + length + rest_for(length) > next_draining:
            continue
        left = room(_day(start, tz)) if room is not None else None
        if left is None or left >= length:
            return start
    return None


def _find_parts(
    busy: _Busy,
    series: Series,
    earliest: datetime,
    remaining: timedelta,
    min_part: timedelta,
    last: datetime,
    tz: tzinfo,
    block: timedelta | None = None,
    room: Callable[[date], timedelta | None] | None = None,
    rest_for: Callable[[timedelta], timedelta] | None = None,
    day_ok: Callable[[date], bool] | None = None,
) -> list[tuple[datetime, datetime]] | None:
    """Fill the earliest gaps with pieces of at least `min_part` (and at most `block`) until `remaining` is
    covered, never putting more on a day than `room` allows.

    A draining step (`rest_for`) rests after every piece before the next one, and before the next draining
    block."""
    zero = timedelta()
    slot = timedelta(seconds=SLOT_SECONDS)
    parts: list[tuple[datetime, datetime]] = []
    placed: dict[date, timedelta] = defaultdict(timedelta)  # what this search already put on each day
    spacing = zero  # what the last piece needs before the next one starts
    for free_start, gap_end, next_draining in _gaps(busy, series, earliest, last, tz, rest_for is not None):
        if day_ok is not None and not parts and not day_ok(_day(free_start, tz)):
            continue  # the step would start on a day that already has its share
        cursor = max(free_start, parts[-1][1] + spacing) if parts else free_start
        while cursor < gap_end:  # a long gap can hold several blocks, with the rest between them
            day = _day(cursor, tz)
            take = min(gap_end - cursor, remaining, block or remaining)
            left = room(day) if room is not None else None
            if left is not None:
                take = min(take, left - placed[day])
            if rest_for is not None and next_draining is not None:
                while take > zero and cursor + take + rest_for(take) > next_draining:
                    take -= slot  # shrink until the rest is over before the next draining block
            if take < min(min_part, remaining):
                break
            if zero < remaining - take < min_part:
                take = remaining - min_part  # leave a piece that is still worth a slot
                if take < min_part:
                    break
            parts.append((cursor, cursor + take))
            placed[day] += take
            remaining -= take
            if remaining <= zero:
                return parts
            if len(parts) >= MAX_PARTS:
                return None
            spacing = rest_for(take) if rest_for is not None else zero
            cursor += take + spacing
    return None


def _room_for(busy: _Busy, daily: timedelta | None) -> Callable[[date], timedelta | None] | None:
    """What is left of the daily budget on a day, or None when there is no daily limit."""
    if daily is None:
        return None
    return lambda day: busy.room(day, daily)


def _reserve(busy: _Busy, start: datetime, end: datetime, draining: bool, limits: Limits, label: str = "") -> None:
    """Take time for a placed step; draining steps also earn rest and count against the day's budget."""
    busy.add(start, end, draining, limits.rest_for(end - start), label)
    if draining:
        busy.charge(start, end)


def _take(
    busy: _Busy, start: datetime, end: datetime, draining: bool, limits: Limits, label: str = "", charge: bool = True
) -> None:
    """Reserve time that is already fixed (finished, running or manually placed work). Time that something of
    higher priority holds is not taken twice, but draining work still counts towards the day's budget (unless
    `charge` is off), and earns its rest when its end is free."""
    cursor = start
    while cursor < end:
        taken = busy.next_overlap(cursor)
        if taken is None or taken[0] >= end:
            busy.add(cursor, end, draining, limits.rest_for(end - start), label)
            break
        if taken[0] > cursor:
            busy.add(cursor, taken[0], draining, label=label)
        cursor = taken[1]
    if draining and charge:
        busy.charge(start, end)


def _span(parts: Iterable[PartPlan]) -> tuple[datetime, datetime] | None:
    ordered = list(parts)
    return (ordered[0].start, ordered[-1].end) if ordered else None


def _placement(parts: list[PartPlan], stored: list[StepPart]) -> Placement:
    parts = [
        PartPlan(
            p.start,
            p.end,
            p.done,
            stored[i].pk if i < len(stored) else None,
            committed=stored[i].committed if i < len(stored) else False,
            why=p.why,
        )
        for i, p in enumerate(parts)
    ]
    span = _span(parts)
    return Placement(span[0] if span else None, span[1] if span else None, parts=tuple(parts))


def _deadline(step: Step, series: Series) -> datetime | None:
    """The step's deadline: its own or its chain's, whichever is earlier."""
    return min((d for d in (step.deadline, series.deadline) if d is not None), default=None)


def _mark_late(placement: Placement, step: Step, series: Series) -> Placement:
    """Flag the parts that end after the step's deadline; the step is late when its last part is."""
    deadline = _deadline(step, series)
    if deadline is None or placement.end is None or placement.end <= deadline:
        return placement
    parts = tuple(replace(part, late=part.end > deadline) for part in placement.parts)
    return replace(placement, late=True, parts=parts)


def _record(series: Series, step: Step, placement: Placement, result: Plan) -> None:
    result.placements[step.pk] = placement
    if placement.late:
        result.late.append(step)
    for number, part in enumerate(placement.parts, start=1):
        result.occurrences.append(
            Occurrence(
                series,
                part.start,
                part.end,
                step=step,
                part=number,
                parts=len(placement.parts),
                late=part.late,
                done=part.done,
                part_pk=part.pk,
                committed=part.committed,
                why=part.why,
            )
        )


def _spread_start(series: Series, now: datetime, floor: datetime | None, tz: tzinfo) -> datetime:
    """Where the spreading of a chain begins: the start of today (so the plan stays put during the day), or
    later if the chain may not start before that (its own earliest start, or the end of what it waits for)."""
    midnight = datetime.combine(now.astimezone(tz).date(), time.min, tzinfo=tz).astimezone(UTC)
    return max(moment for moment in (midnight, series.not_before, floor) if moment is not None)


def _pacing(
    series: Series,
    steps: list[Step],
    stored: dict[int, list[StepPart]],
    now: datetime,
    floor: datetime | None,
    tz: tzinfo,
) -> Callable[[date, dict[date, int]], bool] | None:
    """For a chain spread over its deadline: whether a day may still take another of its steps.

    A day takes up to `ceil(steps left / allowed days left)`: the steps are those, from the start of the spread,
    that haven't begun on an earlier day, and the days run from this one to the deadline. So the work is
    front-loaded and the last day gets what is left, following the plan changes nothing, and a day that could
    not be used raises the cap of the days after it. None: the chain isn't spread."""
    if not series.spread or series.deadline is None:
        return None
    first = _spread_start(series, now, floor, tz).astimezone(tz).date()
    total = 0  # steps from `first` on: the unfinished ones, and those finished since
    for step in steps:
        own = stored.get(step.pk, [])
        if step.done_at is None:
            total += 1
            continue
        began = own[0].start if own else step.start
        total += began is not None and _day(began, tz) >= first
    allowed: list[date] = []
    day = first
    for _ in range(MAX_SPREAD_DAYS):
        if datetime.combine(day, time.min, tzinfo=tz) >= series.deadline:
            break
        if str(day.weekday()) in series.allowed_weekdays:
            allowed.append(day)
        day += timedelta(days=1)

    def may_take(day: date, per_day: dict[date, int]) -> bool:
        left = len(allowed) - bisect_left(allowed, day)
        if left <= 0:
            return True  # after the deadline: nothing to pace
        started = sum(count for earlier, count in per_day.items() if first <= earlier < day)
        return per_day.get(day, 0) < max(1, math.ceil((total - started) / left))

    return may_take


def _choose(
    view: _Busy,
    series: Series,
    step: Step,
    earliest: datetime,
    remaining: timedelta,
    last: datetime,
    tz: tzinfo,
    limits: Limits,
    room: Callable[[date], timedelta | None] | None,
    day_ok: Callable[[date], bool] | None,
) -> list[tuple[datetime, datetime]] | None:
    """Where a step goes: one slot, or (if it may be split, and that finishes it strictly sooner) several."""
    block = limits.block if series.draining else None
    rest_for = limits.rest_for if series.draining else None
    too_long = block is not None and (remaining > block * MAX_PARTS or (remaining > block and not step.splittable))
    whole = (
        None
        if block is not None and remaining > block
        else _find_slot(view, series, earliest, remaining, last, tz, room, rest_for, day_ok)
    )
    chosen: list[tuple[datetime, datetime]] | None = None if whole is None else [(whole, whole + remaining)]
    if step.splittable and not too_long:
        shortest = timedelta(minutes=step.min_part_minutes)
        pieces = _find_parts(
            view,
            series,
            earliest,
            remaining,
            min(shortest, block) if block is not None else shortest,
            last,
            tz,
            block,
            room,
            rest_for,
            day_ok,
        )
        if pieces is not None and (chosen is None or pieces[-1][1] < chosen[-1][1]):
            chosen = pieces
    return chosen


def _held(
    step: Step,
    own: list[StepPart],
    series: Series,
    now: datetime,
    left: timedelta,
    previous_end: datetime | None,
    busy: _Busy,
    limits: Limits,
    working: bool,
    settled: bool,
) -> list[StepPart]:
    """The unfinished parts of a step that keep their stored time, in order from the first one; the rest of the
    step is placed after them. A part holds when it is

    * committed (placed by hand, in any open step): always, even once its time is over;
    * under way (the step you are on): started and not over;
    * frozen: starting within the freeze horizon, with everything before it held, unless something of higher
      priority now sits on its time.

    Under-way and frozen parts let go when the step was moved or shortened since they were placed."""
    held: list[StepPart] = []
    used = timedelta()
    earliest = max(
        (d for d in (series.not_before, step.not_before, step.pinned_not_before) if d is not None), default=None
    )
    for part in own:
        if part.done_at is not None:
            continue
        length = part.end - part.start
        if used + length > left:
            break
        if not part.committed:
            in_order = (previous_end is None or part.start >= previous_end) and (not held or part.start >= held[-1].end)
            allowed = earliest is None or part.start >= earliest
            running = working and not held and part.start <= now < part.end
            frozen = (
                settled
                and limits.freeze > timedelta()
                and part.end > now
                and part.start < now + limits.freeze
                and busy.conflict_end(part.start, part.end) is None
            )
            if not ((running or frozen) and in_order and allowed):
                break
        held.append(part)
        used += length
    return held


def _clock(moment: datetime, tz: tzinfo) -> str:
    local = moment.astimezone(tz)
    return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def _why_held(part: StepPart, now: datetime, limits: Limits) -> str:
    if part.committed:
        return "manually moved: it stays where you put it until you unmark it"
    if part.start <= now:
        return "under way: it keeps its time until you finish it"
    return f"frozen: it starts within the next {_minutes(limits.freeze) // 60} h, so it stays put"


def _order_note(part: StepPart, previous_end: datetime | None, previous_position: int, tz: tzinfo) -> str:
    """A part you placed by hand stays even when the plan changed and the step before it now ends later."""
    if part.committed and previous_end is not None and part.start < previous_end:
        return f" (step {previous_position} now ends {_clock(previous_end, tz)}, after it)"
    return ""


def _why_later(
    series: Series,
    busy: _Busy,
    view: _Busy,
    earliest: datetime,
    start: datetime,
    length: timedelta,
    tz: tzinfo,
    limits: Limits,
    room: Callable[[date], timedelta | None] | None,
    day_ok: Callable[[date], bool] | None,
) -> str:
    """Why a part doesn't start at its earliest time: the first thing in its way."""
    day = _day(earliest, tz)
    if str(day.weekday()) not in series.allowed_weekdays:
        return f"{day:%A} is not one of this chain's days"
    if series.window_start and earliest < datetime.combine(day, series.window_start, tzinfo=tz).astimezone(UTC):
        return f"this chain's window opens at {series.window_start:%H:%M}"
    if series.window_end and earliest >= datetime.combine(day, series.window_end, tzinfo=tz).astimezone(UTC):
        return f"that day's window ended at {series.window_end:%H:%M}"

    def day_limit() -> str | None:
        if room is not None and limits.daily is not None:
            left = room(day)
            if left is not None and left < length:
                return f"{day:%a} has no room left in the {_minutes(limits.daily)} min daily budget"
        if day_ok is not None and not day_ok(day):
            return f"spread evenly: {day:%a} already has its share"
        return None

    def in_the_way() -> str | None:
        holder = busy.holder_at(earliest)
        wide = view.holder_at(earliest)
        if holder is not None:
            text = f"{holder[2] or 'something of higher priority'} until {_clock(holder[1], tz)[-5:]}"
            if wide is not None and wide[1] > holder[1]:
                text += f", then {_minutes(wide[1] - holder[1])} min rest"
            return text
        if wide is not None:
            before = busy.last_before(earliest)
            label = before[2] if before and before[2] else "the last block"
            return f"resting after {label} until {_clock(wide[1], tz)[-5:]}"
        return None

    # pushed to another day: that day's limits come first; on the same day, what holds the time
    checks = (day_limit, in_the_way) if _day(start, tz) != day else (in_the_way, day_limit)
    for check in checks:
        found = check()
        if found:
            return found
    return f"the first free stretch of {_minutes(length)} min"


def hm(span: timedelta) -> str:
    """A length of time for people: "2 h 10 min", "3 h", "45 min"."""
    minutes = round(span.total_seconds() / 60)
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


def _free_time(busy: _Busy, series: Series, begin: datetime, until: datetime, tz: tzinfo, limits: Limits) -> timedelta:
    """How much time the chain could use between `begin` and `until`: the free stretches inside its days and
    window, and per day no more than is left of the daily budget (draining chains)."""
    per_day: dict[date, timedelta] = defaultdict(timedelta)
    for start, gap_end, _ in _gaps(busy.rested() if series.draining else busy, series, begin, until, tz):
        stop = min(gap_end, until)
        if stop > start:
            per_day[_day(start, tz)] += stop - start
    total = timedelta()
    for day, free in per_day.items():
        room = busy.room(day, limits.daily) if series.draining else None
        total += free if room is None else min(free, room)
    return total


def _ends_late(series: Series, step: Step, parts: list[tuple[datetime, datetime]]) -> bool:
    deadline = _deadline(step, series)
    return deadline is not None and parts[-1][1] > deadline


def _place_chain(
    series: Series,
    steps: list[Step],
    stored: dict[int, list[StepPart]],
    busy: _Busy,
    now: datetime,
    last: datetime,
    tz: tzinfo,
    result: Plan,
    floor: datetime | None = None,
    blocked: bool = False,
    limits: Limits = NO_LIMITS,
    needs: list[str] | None = None,
) -> None:
    """Place a chain's steps in order. `floor`: the chain cannot start before this (the chains it waits for
    end then, `needs` are their titles); `blocked`: one of those chains fits nowhere, so neither does this one."""
    previous_end: datetime | None = None
    previous_position = 0
    failed = blocked
    pace = _pacing(series, steps, stored, now, floor, tz)  # a chain spread to its deadline
    per_day: dict[date, int] = defaultdict(int)  # steps of this chain that start on each day
    day_ok = (lambda day: pace(day, per_day)) if pace is not None else None
    if series.deadline is not None:
        todo = timedelta()
        for step in steps:
            if step.done_at is None:
                todo += step.length - sum(
                    (p.end - p.start for p in stored.get(step.pk, []) if p.done_at is not None), timedelta()
                )
        if todo > timedelta():
            begin = _ceil(max(now, series.not_before or now, floor or now))
            free = (
                _free_time(busy, series, begin, series.deadline, tz, limits) if begin < series.deadline else timedelta()
            )
            result.capacity[series.pk] = (todo, free)
    in_hand = True  # the first step that isn't finished is the one being worked on
    settled = True  # every step before this one is finished or fully held, so a later one may be frozen
    for step in sorted(steps, key=lambda s: s.position):
        own = stored.get(step.pk, [])
        if step.done_at is not None:
            # A finished step keeps the time it had, whatever happens to the chains around it.
            fixed = [PartPlan(p.start, p.end, True) for p in own]
            if not fixed and step.start is not None and step.end is not None:
                fixed = [PartPlan(step.start, step.end, True)]
            for part in fixed:
                _take(busy, part.start, part.end, series.draining, limits, series.title)
            placement = _placement(fixed, own)
            _record(series, step, placement, result)
            if placement.start is not None:
                per_day[_day(placement.start, tz)] += 1
            if placement.end is not None:
                previous_end = placement.end
                previous_position = step.position
            continue

        # Finished parts are history too: they stay put and count for rest and the day's budget.
        finished = [PartPlan(p.start, p.end, True) for p in own if p.done_at is not None]
        for part in finished:
            _take(busy, part.start, part.end, series.draining, limits, series.title)
        working, in_hand = in_hand, False
        if failed:
            result.placements[step.pk] = _placement_without_time(finished, own)
            result.unplaceable.append(step)
            continue

        left = step.length - sum((p.end - p.start for p in finished), timedelta())
        held = _held(step, own, series, now, left, previous_end, busy, limits, working, settled)
        for held_part in held:
            _take(busy, held_part.start, held_part.end, series.draining, limits, series.title)
        kept = [
            *finished,
            *(
                PartPlan(
                    p.start, p.end, why=_why_held(p, now, limits) + _order_note(p, previous_end, previous_position, tz)
                )
                for p in held
            ),
        ]
        remaining = step.length - sum((p.end - p.start for p in kept), timedelta())
        settled = settled and remaining <= timedelta()
        if remaining <= timedelta():
            placement = _placement(kept, own)
            _record(series, step, _mark_late(placement, step, series) if held else placement, result)
            if placement.start is not None:
                per_day[_day(placement.start, tz)] += 1
            previous_end = placement.end
            previous_position = step.position
            continue

        bounds = [(now, "the first free time from now")]
        if series.not_before:
            bounds.append((series.not_before, f"the chain starts {_clock(series.not_before, tz)}"))
        if step.not_before:
            bounds.append((step.not_before, f"the step is not before {_clock(step.not_before, tz)}"))
        if step.pinned_not_before:
            bounds.append((step.pinned_not_before, f"you moved it: not before {_clock(step.pinned_not_before, tz)}"))
        if floor:
            bounds.append((floor, f"it waits for {', '.join(needs or ['another chain'])}"))
        if previous_end is not None:
            bounds.append((previous_end, f"right after step {previous_position}"))
        if kept:
            bounds.append((kept[-1].end, "right after its earlier part"))
        earliest = max(
            now,
            series.not_before or now,
            step.not_before or now,
            step.pinned_not_before or now,
            floor or now,
        )
        if previous_end is not None:
            earliest = max(earliest, previous_end)
        if kept:
            earliest = max(earliest, kept[-1].end)
        earliest = _ceil(earliest)

        # only draining steps live under the energy economy: blocks of at most `block`, `daily` per local day,
        # and the rest every block earns before the next draining one
        view = busy.rested() if series.draining else busy
        room = _room_for(busy, limits.daily if series.draining else None)
        chosen = _choose(view, series, step, earliest, remaining, last, tz, limits, room, day_ok)
        capped = day_ok
        if day_ok is not None and (chosen is None or _ends_late(series, step, chosen)):
            # a step that would miss its deadline ignores the day's cap
            chosen = _choose(view, series, step, earliest, remaining, last, tz, limits, room, None) or chosen
            capped = None
        if chosen is None:
            failed = True
            block = limits.block if series.draining else None
            why = ""
            if block is not None and (remaining > block * MAX_PARTS or (remaining > block and not step.splittable)):
                why = f"longer than the {_minutes(block)}-minute limit for one block: allow splitting or shorten it"
            result.placements[step.pk] = _placement_without_time(kept, own, why)
            result.unplaceable.append(step)
            continue
        for start, end in chosen:
            _reserve(busy, start, end, series.draining, limits, series.title)
        binding_text = max(bounds, key=lambda bound: bound[0])[1]
        if chosen[0][0] <= earliest + timedelta(seconds=SLOT_SECONDS):
            first_why = binding_text
        else:
            first_why = _why_later(
                series, busy, view, earliest, chosen[0][0], chosen[0][1] - chosen[0][0], tz, limits, room, capped
            )
        whys = [first_why, *[""] * (len(chosen) - 1)]  # a later part simply follows the free time after the first
        placement = _placement([*kept, *(PartPlan(s, e, why=w) for (s, e), w in zip(chosen, whys, strict=True))], own)
        placement = _mark_late(placement, step, series)
        _record(series, step, placement, result)
        if placement.start is not None:
            per_day[_day(placement.start, tz)] += 1
        previous_end = placement.end
        previous_position = step.position


def _placement_without_time(finished: list[PartPlan], stored: list[StepPart], reason: str = "") -> Placement:
    """A step that fits nowhere: no span, but its finished parts stay stored."""
    placement = _placement(finished, stored)
    return Placement(None, None, unplaceable=True, parts=placement.parts, reason=reason)


def _order(series_list: list[Series], waits: dict[int, set[int]]) -> list[Series]:
    """Series in the order they are served: by priority, but a chain only after the chains it waits for.

    A chain that others wait for takes the highest priority among them, so it is not starved by series that
    rank between the two. A dependency cycle is broken at the best-ranked series and logged.
    """
    by_id = {series.pk: series for series in series_list}
    effective = {pk: series.priority for pk, series in by_id.items()}
    changed = True
    while changed:
        changed = False
        for pk, needs in waits.items():
            for need in needs:
                if effective[need] < effective[pk]:
                    effective[need] = effective[pk]
                    changed = True

    def rank(pk: int) -> tuple[int, Any, int]:
        return -effective[pk], by_id[pk].created_at, pk

    pending = {pk: set(needs) for pk, needs in waits.items()}
    ordered: list[Series] = []
    remaining = set(by_id)
    while remaining:
        ready = [pk for pk in remaining if not pending[pk] & remaining]
        if not ready:
            pick = min(remaining, key=rank)
            logger.warning("planner: dependency cycle involving series %s, ignoring what it waits for", pick)
            pending[pick] = set()
            continue
        pick = min(ready, key=rank)
        ordered.append(by_id[pick])
        remaining.remove(pick)
    return ordered


@dataclass
class _Inputs:
    """What `plan()` was asked to place, so that the same series can be served in different orders."""

    steps: dict[int, list[Step]]  # series pk -> its steps
    parts: dict[int, list[StepPart]]  # step pk -> its stored parts, by index
    changes: dict[tuple[int, datetime], Skip]  # (series pk, original start) -> the occurrence you cancelled or moved
    retimes: list[SeriesRetime]  # "this and following" changes of time
    waits: dict[int, set[int]]  # chain pk -> the chains it waits for
    chains: set[int]  # pks of the chains
    now: datetime
    lo: datetime  # the first occurrence worth listing
    hi: datetime  # the horizon: nothing is placed after this
    tz: tzinfo
    limits: Limits
    titles: dict[int, str]  # series pk -> title
    deadlines: dict[int, datetime]  # chain pk -> its deadline


def _minutes(delta: timedelta) -> int:
    return math.ceil(delta.total_seconds() / 60)


def _is_moved(change: Skip, original: datetime) -> bool:
    """You placed it at another time (a change that only resizes it leaves it to the planner)."""
    return change.moved_to is not None and change.moved_to != original


def _occurrence_length(slot: Slot, change: Skip | None) -> timedelta:
    """How long one occurrence lasts: what its series gives it, unless you resized this one."""
    if change is not None and change.duration_minutes:
        return timedelta(minutes=change.duration_minutes)
    return slot.length


def _reserve_manual(busy: _Busy, order: list[Series], wanted: _Inputs) -> None:
    """What you placed by hand comes before everything else, whatever its priority: the parts you committed to
    (which stay where they are until you unmark them) and the occurrences you moved. The rest plans around it."""
    for series in order:
        if series.kind != Series.Kind.CHAIN:
            continue
        for step in wanted.steps[series.pk]:
            if step.done_at is not None:
                continue
            own = wanted.parts.get(step.pk, [])
            left = step.length - sum((p.end - p.start for p in own if p.done_at is not None), timedelta())
            used = timedelta()
            for part in own:
                if part.done_at is not None:
                    continue
                if not part.committed or used + (part.end - part.start) > left:
                    break
                used += part.end - part.start
                _take(busy, part.start, part.end, series.draining, wanted.limits, series.title, charge=False)
    moved = {pk for (pk, original), change in wanted.changes.items() if _is_moved(change, original)}
    for series in order:
        if series.pk not in moved or series.kind == Series.Kind.CHAIN:
            continue
        for slot in _slots(series, wanted.lo, wanted.hi, wanted.tz, wanted.retimes):
            original = slot.key
            change = wanted.changes.get((series.pk, original))
            if change is not None and _is_moved(change, original):
                length = _occurrence_length(slot, change)
                _take(
                    busy,
                    change.moved_to or original,
                    (change.moved_to or original) + length,
                    series.draining,
                    wanted.limits,
                    series.title,
                )


def _serve(order: list[Series], wanted: _Inputs) -> Plan:
    """Place every series in this order: each takes the time it needs from what the ones before it left."""
    busy = _Busy(wanted.tz)
    _reserve_manual(busy, order, wanted)
    result = Plan(waiting_for={pk: sorted(needs) for pk, needs in wanted.waits.items() if needs}, limits=wanted.limits)
    chain_end: dict[int, datetime] = {}  # when each placed chain's last step ends
    chain_failed: set[int] = set()  # chains with a step that fits nowhere
    for series in order:
        if series.kind == Series.Kind.CHAIN:
            needs = wanted.waits[series.pk]
            floor = max((chain_end[need] for need in needs if need in chain_end), default=None)
            blocked = any(need in chain_failed for need in needs)
            own_steps = wanted.steps[series.pk]
            titles = [wanted.titles.get(need, "") for need in sorted(needs)]
            _place_chain(
                series,
                own_steps,
                wanted.parts,
                busy,
                wanted.now,
                wanted.hi,
                wanted.tz,
                result,
                floor,
                blocked,
                wanted.limits,
                titles,
            )
            placed = [result.placements[step.pk] for step in own_steps]
            if any(placement.unplaceable for placement in placed):
                chain_failed.add(series.pk)
            ends = [placement.end for placement in placed if placement.end is not None]
            if ends:
                chain_end[series.pk] = max(ends)
            continue
        for slot in _slots(series, wanted.lo, wanted.hi, wanted.tz, wanted.retimes):
            original = slot.key
            change = wanted.changes.get((series.pk, original))
            if change is not None and change.moved_to is None:
                continue
            length = _occurrence_length(slot, change)
            by_hand = change is not None and _is_moved(change, original)
            start = change.moved_to if change is not None and by_hand and change.moved_to is not None else slot.start
            end = start + length
            suppressed = not by_hand and busy.conflict_end(start, end) is not None
            if not suppressed and not by_hand:  # what was moved by hand is already reserved
                busy.add(start, end, series.draining, wanted.limits.rest_for(length), series.title)
            result.occurrences.append(
                Occurrence(
                    series,
                    start,
                    end,
                    suppressed=suppressed,
                    moved_from=slot.start if by_hand else None,
                    key=original,
                    natural_minutes=round(slot.length.total_seconds() / 60),
                    skip_pk=change.pk if change is not None else None,
                    why=f"overridden by {busy.conflict_label(start, end) or 'something of higher priority'}"
                    if suppressed
                    else "manually moved: it stays where you put it until you unmark it"
                    if by_hand
                    else "",
                )
            )
    result.occurrences.sort(key=lambda occurrence: occurrence.start)
    return result


def _score(result: Plan) -> tuple[int, int]:
    """Smaller is better: steps that fit nowhere, then steps that end after their deadline."""
    return len(result.unplaceable), len(result.late)


def _prerequisites(pk: int, waits: dict[int, set[int]]) -> set[int]:
    """The chains `pk` waits for, directly or through others."""
    found: set[int] = set()
    frontier = set(waits[pk])
    while frontier:
        found |= frontier
        frontier = {need for chain in frontier for need in waits[chain]} - found
    return found


def _lifts(
    order: list[Series], group: set[int], blockers: set[int], wanted: _Inputs
) -> Iterator[tuple[list[str], list[Series]]]:
    """Orders where `group` (kept in its own order) is served just before the chain `ahead` of it, then the one
    before that, and so on, with the titles that moved. It stops at a fixed event, which outranks the group, and
    at a blocker."""
    members = [series for series in order if series.pk in group]
    ahead = order.index(members[0])
    while ahead > 0 and order[ahead - 1].pk in wanted.chains and order[ahead - 1].pk not in blockers:
        ahead -= 1
        yield (
            [series.title for series in members],
            [*order[:ahead], *members, *(series for series in order[ahead:] if series.pk not in group)],
        )


def _promotions(order: list[Series], late: Plan, wanted: _Inputs) -> Iterator[tuple[int, list[str], list[Series]]]:
    """Orders in which a late chain is served earlier, nearest move first: the chain alone (past chains it
    does not wait for), or together with every chain it waits for. Yields the late chain, what moved, the order."""
    position = {series.pk: index for index, series in enumerate(order)}
    for chain in sorted({step.series_id for step in late.late}, key=position.__getitem__):
        needs = _prerequisites(chain, wanted.waits)
        for movers, moved in _lifts(order, {chain}, needs, wanted):
            yield chain, movers, moved
        if needs:
            for movers, moved in _lifts(order, {chain, *needs}, set(), wanted):
                yield chain, movers, moved


def _late_names(plan_: Plan, wanted: _Inputs) -> str:
    return ", ".join(f"{wanted.titles.get(s.series_id, '')} – {s.title}" for s in plan_.late[:3])


def _explain_lateness(best: Plan, tried: dict[int, list[str]], wanted: _Inputs) -> None:
    """What to tell about each late chain: the time it has against the time it needs, and what the search found."""
    tz = wanted.tz
    for pk in sorted({step.series_id for step in best.late}):
        notes: list[str] = []
        if pk in best.capacity and pk in wanted.deadlines:
            todo, free = best.capacity[pk]
            deadline = _clock(wanted.deadlines[pk], tz)
            if free < todo:
                notes.append(
                    f"needs {hm(todo)} of work before {deadline} but only {hm(free)} is free ({hm(todo - free)} short)"
                )
            else:
                notes.append(
                    f"needs {hm(todo)} before {deadline} and {hm(free)} is free, but the steps must follow one another with their breaks, rest and limits"
                )
        notes.extend(tried.get(pk, []))
        if notes:
            best.notes[pk] = notes


def _meet_deadlines(order: list[Series], result: Plan, wanted: _Inputs) -> Plan:
    """Deadlines come before priority: while a step would end after its deadline, try serving its chain
    earlier, and keep the first order that leaves fewer steps late (or unplaceable). Equal keeps priority."""
    best = result
    tries = 0
    tried: dict[int, list[str]] = {}  # late chain -> orders that tied instead of improving
    improved = True
    while best.late and improved and tries < wanted.limits.tries:
        improved = False
        for chain, movers, candidate_order in _promotions(order, best, wanted):
            if tries >= wanted.limits.tries:
                break
            tries += 1
            candidate = _serve(candidate_order, wanted)
            if _score(candidate) < _score(best):
                order, best, improved = candidate_order, candidate, True
                tried = {}
                break
            if _score(candidate) == _score(best) and {s.pk for s in candidate.late} != {s.pk for s in best.late}:
                text = f"Putting {' and '.join(movers)} first would make {_late_names(candidate, wanted)} late instead."
                if text not in tried.setdefault(chain, []) and len(tried[chain]) < 2:
                    tried[chain].append(text)
    if best.late:
        _explain_lateness(best, tried, wanted)
    return best


def plan(
    series_list: Iterable[Series],
    steps: Iterable[Step],
    skips: Iterable[Skip],
    now: datetime,
    horizon: timedelta = DEFAULT_HORIZON,
    parts: Iterable[StepPart] = (),
    dependencies: Iterable[tuple[int, int]] = (),
    limits: Limits = NO_LIMITS,
    retimes: Iterable[SeriesRetime] = (),
) -> Plan:
    steps_by_series: dict[int, list[Step]] = defaultdict(list)
    for step in steps:
        steps_by_series[step.series_id].append(step)
    parts_by_step: dict[int, list[StepPart]] = defaultdict(list)
    for part in sorted(parts, key=lambda p: p.index):
        parts_by_step[part.step_id].append(part)

    all_series = list(series_list)
    chains = {series.pk for series in all_series if series.kind == Series.Kind.CHAIN}
    waits: dict[int, set[int]] = {series.pk: set() for series in all_series}
    for chain, needs in dependencies:
        if chain in chains and needs in chains and chain != needs:
            waits[chain].add(needs)
    wanted = _Inputs(
        steps=steps_by_series,
        parts=parts_by_step,
        changes={(skip.series_id, skip.original_start): skip for skip in skips},
        retimes=list(retimes),
        waits=waits,
        chains=chains,
        now=now,
        lo=now - LOOKBACK,
        hi=now + horizon,
        tz=timezone.get_current_timezone(),
        limits=limits,
        titles={series.pk: series.title for series in all_series},
        deadlines={series.pk: series.deadline for series in all_series if series.deadline is not None},
    )
    order = _order(all_series, waits)
    return _meet_deadlines(order, _serve(order, wanted), wanted)


def next_part_pks(snapshot: Snapshot) -> dict[int, int]:
    """For each chain, the stored part you can act on: the first unfinished part of its first open step."""
    open_steps: dict[int, int] = {}  # series pk -> its first open step
    for step in sorted(snapshot.steps, key=lambda s: (s.series_id, s.position)):
        if step.done_at is None:
            open_steps.setdefault(step.series_id, step.pk)
    current_step = {step_pk: series_pk for series_pk, step_pk in open_steps.items()}
    found: dict[int, int] = {}
    for part in sorted(snapshot.parts, key=lambda p: p.index):
        series_pk = current_step.get(part.step_id)
        if series_pk is not None and part.done_at is None:
            found.setdefault(series_pk, part.pk)
    return found


def movable_part_pks(snapshot: Snapshot) -> set[int]:
    """Every stored part you can move by hand: the unfinished parts of the steps that are not finished."""
    open_steps = {step.pk for step in snapshot.steps if step.done_at is None}
    return {part.pk for part in snapshot.parts if part.done_at is None and part.step_id in open_steps}


def load() -> Snapshot:
    return Snapshot(
        list(Series.objects.all()),
        list(Step.objects.all()),
        list(Skip.objects.all()),
        list(StepPart.objects.all()),
        list(Series.depends_on.through.objects.values_list("from_series_id", "to_series_id")),
        list(SeriesRetime.objects.all()),
    )


def _limits() -> Limits:
    """The energy economy and the search budget from the settings table (0 turns a limit off)."""
    stored = config.values()
    block, daily = stored["max_block_minutes"], stored["max_daily_minutes"]
    return Limits(
        timedelta(minutes=block) if block > 0 else None,
        timedelta(minutes=daily) if daily > 0 else None,
        stored["rest_minutes_per_hour"],
        timedelta(minutes=stored["full_block_minutes"]),
        stored["deadline_search_tries"],
        timedelta(hours=stored["freeze_hours"]),
    )


def current(now: datetime | None = None, limits: Limits | None = None) -> tuple[Snapshot, Plan]:
    """The plan for what is stored now, without saving it (for pages)."""
    snapshot = load()
    result = plan(
        snapshot.series,
        snapshot.steps,
        snapshot.skips,
        now or timezone.now(),
        parts=snapshot.parts,
        dependencies=snapshot.dependencies,
        limits=limits or _limits(),
        retimes=snapshot.retimes,
    )
    return snapshot, result


@dataclass(frozen=True)
class Moved:
    """A step whose first part now starts somewhere else (None: it had no time, or has none now)."""

    step_pk: int
    label: str  # "Series – 2. Title"
    before: datetime | None
    after: datetime | None


_move_log: ContextVar[list[Moved] | None] = ContextVar("planner_move_log", default=None)


@contextmanager
def record_moves() -> Iterator[list[Moved]]:
    """Collect the steps every `replan()` inside the block moves (what a page tells you after an action)."""
    moves: list[Moved] = []
    token = _move_log.set(moves)
    try:
        yield moves
    finally:
        _move_log.reset(token)


@dataclass
class _Changes:
    """What differs between the stored steps and parts and a fresh plan."""

    moved: list[Moved] = field(default_factory=list)  # steps whose first part starts elsewhere
    changed: list[Step] = field(default_factory=list)  # steps whose parts or time differ
    summary: list[Step] = field(default_factory=list)  # steps whose start, end or flags differ
    to_update: list[StepPart] = field(default_factory=list)
    to_create: list[StepPart] = field(default_factory=list)
    to_delete: list[int] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.changed)


def _diff(snapshot: Snapshot, result: Plan) -> _Changes:
    """Compare the stored plan with a fresh one. Existing part rows are reused by index (so their calendar
    ids survive), extra parts are created and surplus unfinished ones deleted. Updates the loaded objects."""
    stored: dict[int, list[StepPart]] = defaultdict(list)
    for part in sorted(snapshot.parts, key=lambda p: p.index):
        stored[part.step_id].append(part)
    changes = _Changes()
    titles = {series.pk: series.title for series in snapshot.series}
    for step in snapshot.steps:
        placement = result.placements.get(step.pk)
        if placement is None:
            continue
        existing = stored[step.pk]
        touched = False
        for index, wanted in enumerate(placement.parts):
            if index < len(existing):
                part = existing[index]
                if (part.start, part.end) != (wanted.start, wanted.end):
                    part.start, part.end = wanted.start, wanted.end
                    changes.to_update.append(part)
                    touched = True
            else:
                changes.to_create.append(
                    StepPart(step=step, index=index, start=wanted.start, end=wanted.end, done_at=step.done_at)
                )
                touched = True
        if len(existing) > len(placement.parts):
            surplus = [part.pk for part in existing[len(placement.parts) :] if part.done_at is None]
            changes.to_delete.extend(surplus)
            touched = touched or bool(surplus)
        if step.start != placement.start:
            changes.moved.append(
                Moved(
                    step.pk,
                    f"{titles.get(step.series_id, '')} – {step.position}. {step.title}",
                    step.start,
                    placement.start,
                )
            )
        if (step.start, step.end, step.unplaceable, step.late) != (
            placement.start,
            placement.end,
            placement.unplaceable,
            placement.late,
        ):
            step.start, step.end = placement.start, placement.end
            step.unplaceable, step.late = placement.unplaceable, placement.late
            changes.summary.append(step)
            touched = True
        if touched:
            changes.changed.append(step)
    return changes


def replan(now: datetime | None = None, limits: Limits | None = None) -> list[Step]:
    """Re-place everything and save what changed; returns the steps whose parts or time changed."""
    with transaction.atomic():
        snapshot, result = current(now, limits)
        changes = _diff(snapshot, result)
        if changes.to_update:
            StepPart.objects.bulk_update(changes.to_update, ["start", "end"])
        if changes.to_create:
            StepPart.objects.bulk_create(changes.to_create)
        if changes.to_delete:
            StepPart.objects.filter(pk__in=changes.to_delete).delete()
        if changes.summary:
            Step.objects.bulk_update(changes.summary, ["start", "end", "unplaceable", "late"])
    log = _move_log.get()
    if log is not None:
        log.extend(changes.moved)
    return changes.changed


def current_synced(now: datetime | None = None) -> tuple[Snapshot, Plan]:
    """Like `current`, but first brings the stored plan up to date if it has gone stale (time passed, or the
    rules changed since the last write), so what a page shows is what is stored and every part has its row."""
    now = now or timezone.now()
    limits = _limits()
    snapshot, result = current(now, limits)
    if _diff(snapshot, result):
        replan(now, limits)
        snapshot, result = current(now, limits)
    return snapshot, result
