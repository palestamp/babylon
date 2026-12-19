"""The sentences a plan carries: why a part is where it is, and why a chain ends after its deadline."""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta, tzinfo

from .problem import Limits, PartSpec, SeriesSpec
from .result import Plan
from .search import SearchRules, gaps
from .timeline import Timeline, at_local, local_day

PINNED = "pinned: it stays where you put it until you unpin it"


def hm(span: timedelta) -> str:
    """A length of time for people: "2 h 10 min", "3 h", "45 min"."""
    minutes = round(span.total_seconds() / 60)
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


def minutes(delta: timedelta) -> int:
    return math.ceil(delta.total_seconds() / 60)


def clock(moment: datetime, tz: tzinfo) -> str:
    """ "Tue 8 Dec 19:30"."""
    local = moment.astimezone(tz)
    return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def no_room_before(pin: datetime, tz: tzinfo) -> str:
    """Why work has no time: it belongs before something you pinned, and doesn't fit there."""
    return f"no room before what you pinned at {clock(pin, tz)}"


def over_block_limit(block: timedelta) -> str:
    return f"longer than the {minutes(block)}-minute limit for one block: allow splitting or shorten it"


def why_held(part: PartSpec, limits: Limits) -> str:
    if part.pinned:
        return PINNED
    return f"frozen: it is within the next {minutes(limits.freeze) // 60} h, so it stays put"


def order_note(part: PartSpec, previous_end: datetime | None, previous_position: int, tz: tzinfo) -> str:
    """A part you pinned stays even when the plan changed and the step before it now ends later."""
    if part.pinned and previous_end is not None and part.start < previous_end:
        return f" (step {previous_position} now ends {clock(previous_end, tz)}, after it)"
    return ""


def why_later(
    timeline: Timeline,
    rested: Timeline,
    earliest: datetime,
    start: datetime,
    length: timedelta,
    limits: Limits,
    rules: SearchRules,
) -> str:
    """Why a part doesn't start at its earliest time: the first thing in its way. `rested` is the timeline
    the search used (widened by rest for a draining chain), `rules` the rules it ran under."""
    series, tz = rules.series, rules.tz
    day = local_day(earliest, tz)
    if str(day.weekday()) not in series.allowed_weekdays:
        return f"{day:%A} is not one of this chain's days"
    if series.window_start and earliest < at_local(day, series.window_start, tz):
        return f"this chain's window opens at {series.window_start:%H:%M}"
    if series.window_end and earliest >= at_local(day, series.window_end, tz):
        return f"that day's window ended at {series.window_end:%H:%M}"

    def day_limit() -> str | None:
        if rules.room is not None and limits.daily is not None:
            left = rules.room(day)
            if left is not None and left < length:
                return f"{day:%a} has no room left in the {minutes(limits.daily)} min daily budget"
        if rules.pace is not None and not rules.pace(day):
            return f"spread evenly: {day:%a} already has its share"
        return None

    def in_the_way() -> str | None:
        holder = timeline.holder_at(earliest)
        wide = rested.holder_at(earliest)
        if holder is not None:
            text = f"{holder[2] or 'something of higher priority'} until {clock(holder[1], tz)[-5:]}"
            if wide is not None and wide[1] > holder[1]:
                text += f", then {minutes(wide[1] - holder[1])} min rest"
            return text
        if wide is not None:
            before = timeline.last_before(earliest)
            label = before[2] if before and before[2] else "the last block"
            return f"resting after {label} until {clock(wide[1], tz)[-5:]}"
        return None

    # pushed to another day: that day's limits come first; on the same day, what holds the time
    checks = (day_limit, in_the_way) if local_day(start, tz) != day else (in_the_way, day_limit)
    for check in checks:
        found = check()
        if found:
            return found
    return f"the first free stretch of {minutes(length)} min"


def free_time(
    timeline: Timeline, series: SeriesSpec, begin: datetime, until: datetime, tz: tzinfo, limits: Limits
) -> timedelta:
    """How much time the chain could use between `begin` and `until`: the free stretches inside its days and
    window, and per day no more than is left of the daily budget (draining chains)."""
    per_day: dict[date, timedelta] = defaultdict(timedelta)
    for start, gap_end, _ in gaps(timeline.rested() if series.draining else timeline, series, begin, until, tz):
        stop = min(gap_end, until)
        if stop > start:
            per_day[local_day(start, tz)] += stop - start
    total = timedelta()
    for day, free in per_day.items():
        room = timeline.room(day, limits.daily) if series.draining else None
        total += free if room is None else min(free, room)
    return total


def explain_lateness(
    best: Plan,
    late_chains: Iterable[int],
    tried: Mapping[int, list[str]],
    deadlines: Mapping[int, datetime],
    tz: tzinfo,
) -> None:
    """What to tell about each late chain: the time it has against the time it needs, and what the search
    found (`tried`)."""
    for pk in sorted(late_chains):
        notes: list[str] = []
        if pk in best.capacity and pk in deadlines:
            todo, free = best.capacity[pk]
            deadline = clock(deadlines[pk], tz)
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
