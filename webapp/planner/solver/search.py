"""Finding time for one chain step: the free gaps inside the chain's days and window, and the earliest
single slot or set of parts that fits them under the energy rules."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, tzinfo

from .problem import MAX_PARTS, SLOT, Limits, SeriesSpec, StepSpec
from .timeline import Timeline, at_local, local_day

Span = tuple[datetime, datetime]


@dataclass(frozen=True)
class SearchRules:
    """Where and how the steps of one chain may be placed.

    Only draining chains live under the energy economy: blocks of at most `block`, no more than `room` on a
    local day, and the rest every block earns (`rest_for`) before the next draining one. `pace` says whether a
    day may still take another step (a chain spread over its deadline)."""

    series: SeriesSpec
    tz: tzinfo
    horizon: datetime  # nothing is placed after this
    block: timedelta | None = None
    rest_for: Callable[[timedelta], timedelta] | None = None
    room: Callable[[date], timedelta | None] | None = None
    pace: Callable[[date], bool] | None = None

    @classmethod
    def for_chain(
        cls,
        series: SeriesSpec,
        timeline: Timeline,
        limits: Limits,
        horizon: datetime,
        pace: Callable[[date], bool] | None,
    ) -> SearchRules:
        if not series.draining:
            return cls(series, timeline.tz, horizon, pace=pace)
        daily = limits.daily
        return cls(
            series,
            timeline.tz,
            horizon,
            block=limits.block,
            rest_for=limits.rest_for,
            room=(lambda day: timeline.room(day, daily)) if daily is not None else None,
            pace=pace,
        )

    def without_pacing(self) -> SearchRules:
        """The same rules for a step that would miss its deadline: it ignores the day's cap."""
        return replace(self, pace=None)


def gaps(
    timeline: Timeline, series: SeriesSpec, earliest: datetime, last: datetime, tz: tzinfo, rest_aware: bool = False
) -> Iterator[tuple[datetime, datetime, datetime | None]]:
    """Free intervals, in order, inside the chain's allowed weekdays and daily window, and where the next
    draining block begins after each (so a draining step leaves its rest before it, even across a short
    event or the end of the window); None unless `rest_aware`."""
    allowed = set(series.allowed_weekdays)
    day = local_day(earliest, tz)
    last_day = local_day(last, tz)
    while day <= last_day:
        if str(day.weekday()) in allowed:
            opens = at_local(day, series.window_start or time.min, tz)
            if series.window_end:
                closes = at_local(day, series.window_end, tz)
            else:
                closes = at_local(day + timedelta(days=1), time.min, tz)
            cursor = max(earliest, opens)
            while cursor < closes:
                taken = timeline.next_overlap(cursor)
                if taken is None or taken[0] >= closes:
                    yield cursor, closes, timeline.next_draining(closes) if rest_aware else None
                    break
                if taken[0] > cursor:
                    yield cursor, taken[0], timeline.next_draining(taken[0]) if rest_aware else None
                cursor = taken[1]
        day += timedelta(days=1)


def find_slot(timeline: Timeline, earliest: datetime, length: timedelta, rules: SearchRules) -> datetime | None:
    """The first start at or after `earliest` where `length` fits in one free gap (and in the day's room), with
    the rest it earns over before the next draining block."""
    rest_for, tz = rules.rest_for, rules.tz
    for start, end, next_draining in gaps(timeline, rules.series, earliest, rules.horizon, tz, rest_for is not None):
        if rules.pace is not None and not rules.pace(local_day(start, tz)):
            continue
        if end - start < length:
            continue
        if rest_for is not None and next_draining is not None and start + length + rest_for(length) > next_draining:
            continue
        left = rules.room(local_day(start, tz)) if rules.room is not None else None
        if left is None or left >= length:
            return start
    return None


def find_parts(
    timeline: Timeline, earliest: datetime, remaining: timedelta, min_part: timedelta, rules: SearchRules
) -> list[Span] | None:
    """Fill the earliest gaps with pieces of at least `min_part` (and at most `block`) until `remaining` is
    covered, never putting more on a day than its room allows.

    A draining step rests after every piece before the next one, and before the next draining block."""
    zero = timedelta()
    rest_for, block, tz = rules.rest_for, rules.block, rules.tz
    parts: list[Span] = []
    placed: dict[date, timedelta] = defaultdict(timedelta)  # what this search already put on each day
    spacing = zero  # what the last piece needs before the next one starts
    for free_start, gap_end, next_draining in gaps(
        timeline, rules.series, earliest, rules.horizon, tz, rest_for is not None
    ):
        if rules.pace is not None and not parts and not rules.pace(local_day(free_start, tz)):
            continue  # the step would start on a day that already has its share
        cursor = max(free_start, parts[-1][1] + spacing) if parts else free_start
        while cursor < gap_end:  # a long gap can hold several blocks, with the rest between them
            day = local_day(cursor, tz)
            take = min(gap_end - cursor, remaining, block or remaining)
            left = rules.room(day) if rules.room is not None else None
            if left is not None:
                take = min(take, left - placed[day])
            if rest_for is not None and next_draining is not None:
                while take > zero and cursor + take + rest_for(take) > next_draining:
                    take -= SLOT  # shrink until the rest is over before the next draining block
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


def too_long(step: StepSpec, remaining: timedelta, block: timedelta | None) -> bool:
    """The step can't fit under the block limit: it may not be split, or not into few enough parts."""
    return block is not None and (remaining > block * MAX_PARTS or (remaining > block and not step.splittable))


def choose(
    timeline: Timeline, step: StepSpec, earliest: datetime, remaining: timedelta, rules: SearchRules
) -> list[Span] | None:
    """Where a step goes: one slot, or (if it may be split, and that finishes it strictly sooner) several."""
    block = rules.block
    whole = None if block is not None and remaining > block else find_slot(timeline, earliest, remaining, rules)
    chosen = None if whole is None else [(whole, whole + remaining)]
    if step.splittable and not too_long(step, remaining, block):
        shortest = timedelta(minutes=step.min_part_minutes)
        min_part = min(shortest, block) if block is not None else shortest
        pieces = find_parts(timeline, earliest, remaining, min_part, rules)
        if pieces is not None and (chosen is None or pieces[-1][1] < chosen[-1][1]):
            chosen = pieces
    return chosen
