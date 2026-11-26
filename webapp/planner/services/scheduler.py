"""Places every event on the calendar by priority.

`plan()` is a pure function over loaded rows (no queries, nothing written): series are served in order of
priority, each taking the time it needs.

* A single or recurring occurrence that collides with something of higher priority is *suppressed*: it
  stays on the list but takes no time.
* A chain step goes to the earliest free slot inside its chain's weekdays and daily window, after the
  previous step. Steps are never skipped or reordered, so moving one moves the whole tail.
* A step marked splittable may instead be cut into parts that fill several gaps, when that finishes it
  sooner than the earliest single slot. Finished parts stay where they are; only the rest is placed.

`replan()` runs `plan()` over the database and stores the new step times. Call it after every change.
"""

import logging
import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from dateutil.rrule import rrulestr
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Series, Skip, Step, StepPart

logger = logging.getLogger(__name__)

DEFAULT_HORIZON = timedelta(days=365)
LOOKBACK = timedelta(days=30)  # past occurrences kept for display
SLOT_SECONDS = 300  # step starts are rounded up to 5 minutes
MAX_PARTS = 8  # a step is never cut into more pieces than this
SLOT = timedelta(seconds=SLOT_SECONDS)
MAX_RANKED_CHAINS = 8  # chains whose end is minimised one by one, in priority order


@dataclass(frozen=True)
class Limits:
    """The energy economy of draining activities: how long one block of work may be, how much a day holds
    (both for chain steps the planner places), and the rest a block earns before the next draining one."""

    block: timedelta | None = None  # the longest single block
    daily: timedelta | None = None  # the most in one local day
    rest_per_hour: int = 0  # minutes of rest earned per hour of effort

    def rest_for(self, length: timedelta) -> timedelta:
        """Rest after a draining block of `length`. Nothing drains more than a full block, so a long fixed
        event (Work) counts as at most `block`. Rounded up to the 5-minute grid."""
        if self.rest_per_hour <= 0:
            return timedelta()
        effort = min(length, self.block) if self.block is not None else length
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


@dataclass(frozen=True)
class PartPlan:
    start: datetime
    end: datetime
    done: bool = False
    pk: int | None = None  # the stored part this one reuses, if any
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
    bands: list[str] = field(default_factory=list)  # "greedy" or "cp-sat" for each group of chains placed together
    waiting_for: dict[int, list[int]] = field(default_factory=dict)  # chain id -> the chains it waits for


@dataclass
class Snapshot:
    series: list[Series]
    steps: list[Step]
    skips: list[Skip]
    parts: list[StepPart]
    dependencies: list[tuple[int, int]]  # (chain, chain it waits for)


class _Busy:
    """Disjoint intervals already taken, sorted by start (so also by end)."""

    def __init__(self, tz: tzinfo | None = None) -> None:
        self.tz = tz or timezone.get_current_timezone()
        self.starts: list[datetime] = []
        self.ends: list[datetime] = []
        self.draining: list[bool] = []  # whether the interval begins with a draining block
        self.rests: list[timedelta] = []  # the rest a draining interval earns after it
        self.daily: dict[date, timedelta] = {}  # draining chain work already placed, per local day
        self._rested: _Busy | None = None

    def add(self, start: datetime, end: datetime, draining: bool = False, rest: timedelta = timedelta()) -> None:
        index = bisect_right(self.starts, start)
        self.starts.insert(index, start)
        self.ends.insert(index, end)
        self.draining.insert(index, draining)
        self.rests.insert(index, rest if draining else timedelta())
        self._rested = None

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

    def copy(self) -> _Busy:
        other = _Busy(self.tz)
        other.starts, other.ends, other.draining = list(self.starts), list(self.ends), list(self.draining)
        other.rests = list(self.rests)
        other.daily = dict(self.daily)
        return other

    def rested(self) -> _Busy:
        """A copy where every draining interval is widened, on its right only, by the rest it earns (overlaps
        merged). A placed block must start outside it; `draining` then says which gaps end at a draining block."""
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
        self._rested = wider
        return wider

    def conflict_end(self, start: datetime, end: datetime) -> datetime | None:
        """End of the first taken interval overlapping [start, end), else None."""
        index = bisect_right(self.ends, start)
        if index < len(self.starts) and self.starts[index] < end:
            return self.ends[index]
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


def _gaps(
    busy: _Busy, series: Series, earliest: datetime, last: datetime, tz: tzinfo, rest_aware: bool = False
) -> Iterator[tuple[datetime, datetime, bool]]:
    """Free intervals, in order, inside the chain's allowed weekdays and daily window. The flag says the gap
    ends at a draining block (so a draining step must leave its rest before it); only set when `rest_aware`."""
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
                    yield cursor, closes, False
                    break
                if taken[0] > cursor:
                    yield cursor, taken[0], rest_aware and taken[2]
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
) -> datetime | None:
    """The first start at or after `earliest` where `length` fits in one free gap (and in the day's room).

    `rest_for` (draining steps) is the rest the block earns: it must fit before a draining block that follows."""
    for start, end, before_draining in _gaps(busy, series, earliest, last, tz, rest_for is not None):
        need = length + (rest_for(length) if rest_for is not None and before_draining else timedelta())
        if end - start >= need and (room is None or (room(_day(start, tz)) or length) >= length):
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
) -> list[tuple[datetime, datetime]] | None:
    """Fill the earliest gaps with pieces of at least `min_part` (and at most `block`) until `remaining` is
    covered, never putting more on a day than `room` allows.

    A draining step (`rest_for`) rests after every piece before the next one, and before a draining block
    that follows a gap."""
    zero = timedelta()
    slot = timedelta(seconds=SLOT_SECONDS)
    parts: list[tuple[datetime, datetime]] = []
    placed: dict[date, timedelta] = defaultdict(timedelta)  # what this search already put on each day
    spacing = zero  # what the last piece needs before the next one starts
    for free_start, gap_end, before_draining in _gaps(busy, series, earliest, last, tz, rest_for is not None):
        cursor = max(free_start, parts[-1][1] + spacing) if parts else free_start
        while cursor < gap_end:  # a long gap can hold several blocks, with the rest between them
            day = _day(cursor, tz)
            take = min(gap_end - cursor, remaining, block or remaining)
            left = room(day) if room is not None else None
            if left is not None:
                take = min(take, left - placed[day])
            if rest_for is not None and before_draining:
                while take > zero and take + rest_for(take) > gap_end - cursor:
                    take -= slot  # shrink until the rest still fits before the draining block ahead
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
            spacing = max(rest_for(take) if rest_for is not None else zero, slot if block is not None else zero)
            cursor += take + spacing
    return None


def _room_for(busy: _Busy, daily: timedelta | None) -> Callable[[date], timedelta | None] | None:
    """What is left of the daily budget on a day, or None when there is no daily limit."""
    if daily is None:
        return None
    return lambda day: busy.room(day, daily)


def _reserve(busy: _Busy, start: datetime, end: datetime, draining: bool, limits: Limits) -> None:
    """Take time for a placed step; draining steps also earn rest and count against the day's budget."""
    busy.add(start, end, draining, limits.rest_for(end - start))
    if draining:
        busy.charge(start, end)


def _take(busy: _Busy, start: datetime, end: datetime, draining: bool, limits: Limits) -> None:
    """Reserve time that is already fixed (a finished part), unless something of higher priority holds it."""
    if busy.conflict_end(start, end) is None:
        _reserve(busy, start, end, draining, limits)


def _span(parts: Iterable[PartPlan]) -> tuple[datetime, datetime] | None:
    ordered = list(parts)
    return (ordered[0].start, ordered[-1].end) if ordered else None


def _placement(parts: list[PartPlan], stored: list[StepPart]) -> Placement:
    parts = [PartPlan(p.start, p.end, p.done, stored[i].pk if i < len(stored) else None) for i, p in enumerate(parts)]
    span = _span(parts)
    return Placement(span[0] if span else None, span[1] if span else None, parts=tuple(parts))


def _mark_late(placement: Placement, step: Step, series: Series) -> Placement:
    """Flag the parts that end after the step's deadline (the step's own or its chain's, whichever is earlier);
    the step is late when its last part is."""
    deadline = min((d for d in (step.deadline, series.deadline) if d is not None), default=None)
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
            )
        )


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
) -> None:
    """Place a chain's steps in order. `floor`: the chain cannot start before this (the chains it waits for
    end then); `blocked`: one of those chains fits nowhere, so neither does this one."""
    gap = timedelta(minutes=series.min_gap_minutes)
    previous_end: datetime | None = None
    failed = blocked
    for step in sorted(steps, key=lambda s: s.position):
        if failed:
            result.placements[step.pk] = Placement(None, None, unplaceable=True)
            result.unplaceable.append(step)
            continue
        own = stored.get(step.pk, [])
        if step.done_at is not None:
            # A finished step keeps the time it had; it only takes it if nothing of higher priority has it.
            fixed = [PartPlan(p.start, p.end, True) for p in own]
            if not fixed and step.start is not None and step.end is not None:
                fixed = [PartPlan(step.start, step.end, True)]
            for part in fixed:
                _take(busy, part.start, part.end, series.draining, limits)
            placement = _placement(fixed, own)
            _record(series, step, placement, result)
            if placement.end is not None:
                previous_end = placement.end
            continue

        finished = [PartPlan(p.start, p.end, True) for p in own if p.done_at is not None]
        for part in finished:
            _take(busy, part.start, part.end, series.draining, limits)
        remaining = step.length - sum((p.end - p.start for p in finished), timedelta())
        if remaining <= timedelta():
            placement = _placement(finished, own)
            _record(series, step, placement, result)
            previous_end = placement.end
            continue

        earliest = max(
            now,
            series.not_before or now,
            step.not_before or now,
            step.pinned_not_before or now,
            floor or now,
        )
        if previous_end is not None:
            earliest = max(earliest, previous_end + gap)
        if finished:
            earliest = max(earliest, finished[-1].end)
        earliest = _ceil(earliest)

        # only draining steps live under the energy economy: blocks of at most `block`, `daily` per local day,
        # and the rest every block earns before the next draining one
        view = busy.rested() if series.draining else busy
        block = limits.block if series.draining else None
        daily = limits.daily if series.draining else None
        room = _room_for(busy, daily)
        rest_for = limits.rest_for if series.draining else None
        too_long = block is not None and (remaining > block * MAX_PARTS or (remaining > block and not step.splittable))
        whole = (
            None
            if block is not None and remaining > block
            else _find_slot(view, series, earliest, remaining, last, tz, room, rest_for)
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
            )
            # cut the step only when that finishes it strictly sooner than the earliest single slot
            if pieces is not None and (chosen is None or pieces[-1][1] < chosen[-1][1]):
                chosen = pieces
        if chosen is None:
            failed = True
            why = ""
            if too_long and block is not None:
                why = f"longer than the {_minutes(block)}-minute limit for one block: allow splitting or shorten it"
            result.placements[step.pk] = _placement_without_time(finished, own, why)
            result.unplaceable.append(step)
            continue
        for start, end in chosen:
            _reserve(busy, start, end, series.draining, limits)
        placement = _placement([*finished, *(PartPlan(s, e) for s, e in chosen)], own)
        placement = _mark_late(placement, step, series)
        _record(series, step, placement, result)
        previous_end = placement.end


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
class _State:
    """Everything `plan()` builds up while it serves the series in order."""

    busy: _Busy
    result: Plan
    chain_end: dict[int, datetime] = field(default_factory=dict)  # when each placed chain's last step ends
    chain_failed: set[int] = field(default_factory=set)  # chains with a step that fits nowhere

    def copy(self) -> _State:
        result = Plan(
            occurrences=list(self.result.occurrences),
            placements=dict(self.result.placements),
            unplaceable=list(self.result.unplaceable),
            late=list(self.result.late),
            waiting_for=self.result.waiting_for,
            bands=list(self.result.bands),
        )
        return _State(self.busy.copy(), result, dict(self.chain_end), set(self.chain_failed))


@dataclass
class ModelStep:
    """A step the optimizer may move: not finished, and placeable (the greedy planner found room for it)."""

    step: Step
    series: Series
    remaining: timedelta  # what is left to place (finished parts excluded)
    earliest: datetime  # nothing may start before this (everything except the previous step in the band)
    deadline: datetime | None
    gap: timedelta  # the chain's break between one step and the next


@dataclass
class BandProblem:
    """A group of chains placed together: what an optimizer needs to know, and nothing else."""

    chains: list[Series]  # in the order they are served
    steps: dict[int, list[ModelStep]]  # chain pk -> its steps to place, in order
    waits_in_band: dict[int, list[int]]  # chain pk -> chains of this band whose last step it must follow
    busy: _Busy  # what is taken before this band (never modified)
    base: datetime  # the first slot: `now` rounded up
    last: datetime  # nothing is placed after this (the horizon)
    tz: tzinfo
    greedy_end: datetime  # where the greedy plan of this band ends: a feasible upper bound
    limits: Limits = NO_LIMITS


Proposal = dict[int, list[tuple[datetime, datetime]]]  # step pk -> its parts
Optimizer = Callable[[BandProblem], Proposal | None]


def _greedy_band(
    band: list[Series],
    state: _State,
    steps_by_series: dict[int, list[Step]],
    parts_by_step: dict[int, list[StepPart]],
    waits: dict[int, set[int]],
    now: datetime,
    last: datetime,
    tz: tzinfo,
    limits: Limits,
) -> None:
    for series in band:
        floor = max((state.chain_end[need] for need in waits[series.pk] if need in state.chain_end), default=None)
        blocked = any(need in state.chain_failed for need in waits[series.pk])
        own_steps = steps_by_series[series.pk]
        _place_chain(
            series,
            own_steps,
            parts_by_step,
            state.busy,
            now,
            last,
            tz,
            state.result,
            floor,
            blocked,
            limits,
        )
        placed = [state.result.placements[step.pk] for step in own_steps]
        if any(placement.unplaceable for placement in placed):
            state.chain_failed.add(series.pk)
        ends = [placement.end for placement in placed if placement.end is not None]
        if ends:
            state.chain_end[series.pk] = max(ends)


def _minutes(delta: timedelta) -> int:
    return math.ceil(delta.total_seconds() / 60)


def _band_problem(
    band: list[Series],
    before: _State,
    trial: _State,
    steps_by_series: dict[int, list[Step]],
    waits: dict[int, set[int]],
    now: datetime,
    last: datetime,
    tz: tzinfo,
    limits: Limits,
) -> BandProblem:
    """Describe the band for an optimizer, from the greedy plan `trial` (which shows what is placeable)."""
    placements = trial.result.placements
    steps: dict[int, list[ModelStep]] = {}
    for series in band:
        gap = timedelta(minutes=series.min_gap_minutes)
        previous_end: datetime | None = None  # end of the finished work before the first step to place
        model: list[ModelStep] = []
        for step in sorted(steps_by_series[series.pk], key=lambda s: s.position):
            placement = placements[step.pk]
            finished = [p for p in placement.parts if p.done]
            remaining = step.length - sum((p.end - p.start for p in finished), timedelta())
            if step.done_at is not None or remaining <= timedelta() or placement.unplaceable:
                if placement.end is not None and not model:
                    previous_end = placement.end
                continue
            lower = [now, series.not_before, step.not_before, step.pinned_not_before]
            if finished:
                lower.append(finished[-1].end)
            if not model and previous_end is not None:
                lower.append(previous_end + gap)
            model.append(
                ModelStep(
                    step=step,
                    series=series,
                    remaining=remaining,
                    earliest=lower_bound(lower),
                    deadline=min((d for d in (step.deadline, series.deadline) if d is not None), default=None),
                    gap=gap,
                )
            )
        if model:
            steps[series.pk] = model

    in_band = set(steps)
    waits_in_band = {pk: sorted(waits[pk] & in_band) for pk in steps if waits[pk] & in_band}
    for pk, chain_steps in steps.items():
        # chains waited for outside the band (or with nothing left to place) hold the first step back
        floor = max(
            (trial.chain_end[need] for need in waits[pk] if need not in in_band and need in trial.chain_end),
            default=None,
        )
        if floor is not None:
            chain_steps[0].earliest = _ceil(max(chain_steps[0].earliest, floor))
    taken = before.busy.copy()
    for series in band:
        for step in steps_by_series[series.pk]:
            for part in placements[step.pk].parts:
                if part.done:  # finished work stays where it happened, and still counts as taken
                    _take(taken, part.start, part.end, series.draining, limits)
    ends = [p.end for chain in band for p in (placements[s.pk] for s in steps_by_series[chain.pk]) if p.end]
    return BandProblem(
        chains=[series for series in band if series.pk in steps],
        steps=steps,
        waits_in_band=waits_in_band,
        busy=taken,
        base=_ceil(now),
        last=last,
        tz=tz,
        greedy_end=max(ends, default=_ceil(now)),
        limits=limits,
    )


def lower_bound(moments: Iterable[datetime | None]) -> datetime:
    return _ceil(max(moment for moment in moments if moment is not None))


def _inside_window(series: Series, start: datetime, end: datetime, tz: tzinfo) -> bool:
    day = start.astimezone(tz).date()
    if str(day.weekday()) not in series.allowed_weekdays:
        return False
    opens = datetime.combine(day, series.window_start or time.min, tzinfo=tz).astimezone(UTC)
    if series.window_end:
        closes = datetime.combine(day, series.window_end, tzinfo=tz).astimezone(UTC)
    else:
        closes = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    return opens <= start and end <= closes


def _violations(problem: BandProblem, proposal: Proposal) -> list[str]:
    """Every rule, checked again from scratch on an optimizer's answer (it must not be trusted blindly)."""
    errors: list[str] = []
    limits = problem.limits
    placed: list[tuple[datetime, datetime, bool]] = []
    load: dict[date, timedelta] = defaultdict(timedelta)  # draining work per local day in this proposal
    ends: dict[int, datetime] = {}
    starts: dict[int, datetime] = {}
    for chain in problem.chains:
        previous_end: datetime | None = None
        for model in problem.steps[chain.pk]:
            name = f"step {model.step.pk}"
            parts = sorted(proposal.get(model.step.pk, []))
            if not parts:
                errors.append(f"{name}: no parts")
                continue
            if sum((e - s for s, e in parts), timedelta()) != model.remaining:
                errors.append(f"{name}: wrong total length")
            if len(parts) > (MAX_PARTS if model.step.splittable else 1):
                errors.append(f"{name}: too many parts")
            shortest = timedelta(minutes=model.step.min_part_minutes)
            block = problem.limits.block if chain.draining else None
            for index, (start, end) in enumerate(parts):
                if block is not None and end - start > block:
                    errors.append(f"{name}: a block longer than the limit")
                if chain.draining:
                    load[start.astimezone(problem.tz).date()] += end - start
                if len(parts) > 1 and end - start < shortest:
                    errors.append(f"{name}: part shorter than the minimum")
                if start.timestamp() % SLOT_SECONDS:
                    errors.append(f"{name}: start off the 5-minute grid")
                if start < model.earliest:
                    errors.append(f"{name}: before its earliest start")
                if not _inside_window(chain, start, end, problem.tz):
                    errors.append(f"{name}: outside the chain's days or window")
                if problem.busy.conflict_end(start, end) is not None:
                    errors.append(f"{name}: overlaps something already placed")
                if index and start < parts[index - 1][1] + (
                    max(limits.rest_for(parts[index - 1][1] - parts[index - 1][0]), SLOT) if block else timedelta()
                ):
                    errors.append(f"{name}: parts overlap or are too close")
                placed.append((start, end, chain.draining))
            if previous_end is not None and parts[0][0] < previous_end + model.gap:
                errors.append(f"{name}: starts before the previous step is over")
            previous_end = parts[-1][1]
            starts.setdefault(chain.pk, parts[0][0])
            ends[chain.pk] = parts[-1][1]
    placed.sort()
    for (_, end, _), (start, _, _) in zip(placed, placed[1:], strict=False):
        if start < end:
            errors.append("two steps overlap")
    # rest: a draining block is followed by the rest it earns before the next draining block
    blocks = [(s, e, limits.rest_for(e - s), True) for s, e, d in placed if d]
    blocks += [
        (s, e, rest, False)
        for s, e, d, rest in zip(
            problem.busy.starts, problem.busy.ends, problem.busy.draining, problem.busy.rests, strict=True
        )
        if d
    ]
    blocks.sort(key=lambda block_: block_[0])
    for (_, end, rest, mine), (start, _, _, other_mine) in zip(blocks, blocks[1:], strict=False):
        if (mine or other_mine) and start < end + rest:
            errors.append("a draining block starts before the rest after the previous one is over")
    for day, amount in load.items():
        room = problem.busy.room(day, problem.limits.daily)
        if room is not None and amount > room:
            errors.append(f"more draining work on {day} than the daily limit")
    errors.extend(
        f"chain {pk} starts before chain {need} is over"
        for pk, needs in problem.waits_in_band.items()
        for need in needs
        if starts[pk] < ends[need]
    )
    return errors


def _objective(band: list[Series], steps_by_series: dict[int, list[Step]], result: Plan) -> tuple[Any, ...]:
    """What the optimizer minimises, in order: late steps (heavier for higher priority), when each chain
    ends (higher priority first), everything's end, and the number of pieces."""
    weights = {series.pk: len(band) - index for index, series in enumerate(band)}
    late = 0
    ends: list[float] = []
    total = 0.0
    pieces = 0
    for series in band:
        last = 0.0
        for step in steps_by_series[series.pk]:
            placement = result.placements[step.pk]
            late += weights[series.pk] * placement.late
            pieces += len(placement.parts)
            if placement.end is not None:
                last = max(last, placement.end.timestamp())
                total += placement.end.timestamp()
        ends.append(last)
    return (late, tuple(ends[:MAX_RANKED_CHAINS]), total, pieces)


def _apply_proposal(
    band: list[Series],
    before: _State,
    trial: _State,
    problem: BandProblem,
    proposal: Proposal,
    steps_by_series: dict[int, list[Step]],
    waits: dict[int, set[int]],
    parts_by_step: dict[int, list[StepPart]],
) -> _State:
    """The state after the band if the optimizer's parts are used for the steps it moved."""
    state = before.copy()
    moved = {model.step.pk for chain in problem.steps.values() for model in chain}
    for series in band:
        failed = any(need in state.chain_failed for need in waits[series.pk])
        for step in sorted(steps_by_series[series.pk], key=lambda s: s.position):
            greedy = trial.result.placements[step.pk]
            if step.pk in moved:
                finished = [PartPlan(p.start, p.end, True) for p in greedy.parts if p.done]
                for part in finished:
                    _take(state.busy, part.start, part.end, series.draining, problem.limits)
                new = [PartPlan(s, e) for s, e in sorted(proposal[step.pk])]
                for part in new:
                    _reserve(state.busy, part.start, part.end, series.draining, problem.limits)
                placement = _placement([*finished, *new], parts_by_step.get(step.pk, []))
                placement = _mark_late(placement, step, series)
                _record(series, step, placement, state.result)
            elif greedy.unplaceable or failed:
                state.result.placements[step.pk] = greedy
                state.result.unplaceable.append(step)
                state.chain_failed.add(series.pk)
            else:
                for part in greedy.parts:
                    _take(state.busy, part.start, part.end, series.draining, problem.limits)
                _record(series, step, greedy, state.result)
        ends = [
            state.result.placements[step.pk].end
            for step in steps_by_series[series.pk]
            if state.result.placements[step.pk].end is not None
        ]
        if ends:
            state.chain_end[series.pk] = max(e for e in ends if e is not None)
    return state


def _place_band(
    band: list[Series],
    state: _State,
    steps_by_series: dict[int, list[Step]],
    parts_by_step: dict[int, list[StepPart]],
    waits: dict[int, set[int]],
    now: datetime,
    last: datetime,
    tz: tzinfo,
    optimizer: Optimizer | None,
    limits: Limits,
) -> None:
    """Place a group of chains: greedily, then let the optimizer try to do better and keep what it proves."""
    trial = state.copy()
    _greedy_band(band, trial, steps_by_series, parts_by_step, waits, now, last, tz, limits)
    chosen, planner = trial, "greedy"
    if optimizer is not None:
        problem = _band_problem(band, state, trial, steps_by_series, waits, now, last, tz, limits)
        if problem.steps:
            proposal = None
            try:
                proposal = optimizer(problem)
            except Exception:
                logger.exception("planner: the optimizer failed, keeping the greedy plan")
            if proposal is not None:
                errors = _violations(problem, proposal)
                if errors:
                    logger.warning(
                        "planner: the optimizer's plan breaks rules (%s); keeping the greedy plan", errors[:3]
                    )
                else:
                    candidate = _apply_proposal(
                        band, state, trial, problem, proposal, steps_by_series, waits, parts_by_step
                    )
                    if _objective(band, steps_by_series, candidate.result) <= _objective(
                        band, steps_by_series, trial.result
                    ):
                        chosen, planner = candidate, "cp-sat"
    chosen.result.bands.append(planner)
    state.busy, state.result = chosen.busy, chosen.result
    state.chain_end, state.chain_failed = chosen.chain_end, chosen.chain_failed


def plan(
    series_list: Iterable[Series],
    steps: Iterable[Step],
    skips: Iterable[Skip],
    now: datetime,
    horizon: timedelta = DEFAULT_HORIZON,
    parts: Iterable[StepPart] = (),
    dependencies: Iterable[tuple[int, int]] = (),
    optimizer: Optimizer | None = None,
    limits: Limits = NO_LIMITS,
) -> Plan:
    tz = timezone.get_current_timezone()
    lo, hi = now - LOOKBACK, now + horizon
    skipped = {(skip.series_id, skip.original_start) for skip in skips}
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
    state = _State(_Busy(tz), Plan(waiting_for={pk: sorted(needs) for pk, needs in waits.items() if needs}))

    ordered = _order(all_series, waits)
    index = 0
    while index < len(ordered):
        series = ordered[index]
        if series.kind == Series.Kind.CHAIN:
            # chains served one after the other (no fixed event of in-between priority) are placed together
            band: list[Series] = []
            while index < len(ordered) and ordered[index].kind == Series.Kind.CHAIN:
                band.append(ordered[index])
                index += 1
            _place_band(band, state, steps_by_series, parts_by_step, waits, now, hi, tz, optimizer, limits)
            continue
        index += 1
        length = timedelta(minutes=series.duration_minutes or 0)
        for start in _occurrence_starts(series, lo, hi, tz):
            if (series.pk, start) in skipped:
                continue
            end = start + length
            suppressed = state.busy.conflict_end(start, end) is not None
            if not suppressed:
                state.busy.add(start, end, series.draining, limits.rest_for(length))
            state.result.occurrences.append(Occurrence(series, start, end, suppressed=suppressed))
    result = state.result
    result.occurrences.sort(key=lambda occurrence: occurrence.start)
    return result


def load() -> Snapshot:
    return Snapshot(
        list(Series.objects.all()),
        list(Step.objects.all()),
        list(Skip.objects.all()),
        list(StepPart.objects.all()),
        list(Series.depends_on.through.objects.values_list("from_series_id", "to_series_id")),
    )


def _limits() -> Limits:
    """The energy economy from the settings (0 turns a limit off)."""
    block, daily = settings.PLANNER_MAX_BLOCK_MINUTES, settings.PLANNER_MAX_DAILY_MINUTES
    return Limits(
        timedelta(minutes=block) if block > 0 else None,
        timedelta(minutes=daily) if daily > 0 else None,
        settings.PLANNER_REST_MINUTES_PER_HOUR,
    )


def _optimizer() -> Optimizer | None:
    """The CP-SAT optimizer, unless the planner is set to greedy only (`PLANNER_SOLVER=greedy`)."""
    if settings.PLANNER_SOLVER != "cpsat":
        return None
    from .solver import optimize_band  # noqa: PLC0415  # solver.py imports this module

    return optimize_band


def current(now: datetime | None = None) -> tuple[Snapshot, Plan]:
    """The plan for what is stored now, without saving it (for pages)."""
    snapshot = load()
    result = plan(
        snapshot.series,
        snapshot.steps,
        snapshot.skips,
        now or timezone.now(),
        parts=snapshot.parts,
        dependencies=snapshot.dependencies,
        optimizer=_optimizer(),
        limits=_limits(),
    )
    return snapshot, result


@dataclass
class _Changes:
    """What differs between the stored steps and parts and a fresh plan."""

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
            changes.to_delete.extend(part.pk for part in existing[len(placement.parts) :])
            touched = True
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


def replan(now: datetime | None = None) -> list[Step]:
    """Re-place everything and save what changed; returns the steps whose parts or time changed."""
    with transaction.atomic():
        snapshot, result = current(now)
        changes = _diff(snapshot, result)
        if changes.to_update:
            StepPart.objects.bulk_update(changes.to_update, ["start", "end"])
        if changes.to_create:
            StepPart.objects.bulk_create(changes.to_create)
        if changes.to_delete:
            StepPart.objects.filter(pk__in=changes.to_delete).delete()
        if changes.summary:
            Step.objects.bulk_update(changes.summary, ["start", "end", "unplaceable", "late"])
    return changes.changed


def current_synced(now: datetime | None = None) -> tuple[Snapshot, Plan]:
    """Like `current`, but first brings the stored plan up to date if it has gone stale (time passed, or the
    rules changed since the last write), so what a page shows is what is stored and every part has its row."""
    now = now or timezone.now()
    snapshot, result = current(now)
    if _diff(snapshot, result):
        replan(now)
        snapshot, result = current(now)
    return snapshot, result
