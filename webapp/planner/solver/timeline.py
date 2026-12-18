"""The time already taken while a plan is made, and the local-time arithmetic around it."""

import math
from bisect import bisect_left, bisect_right
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from .problem import SLOT_SECONDS, Limits


def local_naive(moment: datetime, tz: tzinfo) -> datetime:
    return moment.astimezone(tz).replace(tzinfo=None)


def local_day(moment: datetime, tz: tzinfo) -> date:
    return moment.astimezone(tz).date()


def at_local(day: date, clock: time, tz: tzinfo) -> datetime:
    """`clock` on `day` in local time, as UTC."""
    return datetime.combine(day, clock, tzinfo=tz).astimezone(UTC)


def ceil_to_slot(moment: datetime) -> datetime:
    """Round up to the next slot boundary."""
    seconds = math.ceil(moment.timestamp() / SLOT_SECONDS) * SLOT_SECONDS
    return datetime.fromtimestamp(seconds, UTC)


class Timeline:
    """Disjoint intervals already taken, sorted by start (so also by end).

    Each interval remembers whether it begins with a draining block, the rest it earns after it (draining
    only), and what holds it (a series title, to explain why something else went elsewhere). It also counts
    the draining chain work placed on each local day, against the daily budget."""

    def __init__(self, tz: tzinfo) -> None:
        self.tz = tz
        self.starts: list[datetime] = []
        self.ends: list[datetime] = []
        self.draining: list[bool] = []
        self.rests: list[timedelta] = []
        self.labels: list[str] = []
        self.daily: dict[date, timedelta] = {}
        self._rested: Timeline | None = None
        self._draining_starts: list[datetime] | None = None

    # --- taking time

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
            piece_end = min(end, at_local(day + timedelta(days=1), time.min, self.tz))
            self.daily[day] = self.daily.get(day, timedelta()) + (piece_end - cursor)
            cursor = piece_end

    def reserve(
        self, start: datetime, end: datetime, draining: bool, limits: Limits, label: str = "", charge: bool = True
    ) -> None:
        """Take [start, end) for `label`. Time already taken (fixed work can overlap what holds it) is not taken
        twice; a draining block earns its rest when its end is free, and counts towards the day's budget unless
        `charge` is off (fixed events don't use the budget)."""
        cursor = start
        while cursor < end:
            taken = self.next_overlap(cursor)
            if taken is None or taken[0] >= end:
                self.add(cursor, end, draining, limits.rest_for(end - start), label)
                break
            if taken[0] > cursor:
                self.add(cursor, taken[0], draining, label=label)
            cursor = taken[1]
        if draining and charge:
            self.charge(start, end)

    # --- the daily budget and rest

    def room(self, day: date, limit: timedelta | None) -> timedelta | None:
        """How much more draining work fits on `day` under the daily `limit` (None: no limit)."""
        if limit is None:
            return None
        return max(timedelta(), limit - self.daily.get(day, timedelta()))

    def rested(self) -> Timeline:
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
        wider = Timeline(self.tz)
        wider.starts = [span[0] for span in merged]
        wider.ends = [span[1] for span in merged]
        wider.draining = [bool(span[2]) for span in merged]
        wider.rests = [timedelta()] * len(merged)
        wider.labels = [""] * len(merged)
        self._rested = wider
        return wider

    def next_draining(self, moment: datetime) -> datetime | None:
        """Start of the first draining interval that begins at or after `moment`."""
        if self._draining_starts is None:
            self._draining_starts = [
                start for start, draining in zip(self.starts, self.draining, strict=True) if draining
            ]
        index = bisect_left(self._draining_starts, moment)
        return self._draining_starts[index] if index < len(self._draining_starts) else None

    # --- looking up what is taken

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

    def taken_within(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime, str]]:
        """The taken stretches inside [start, end), clipped to it, with what holds each."""
        found = []
        index = bisect_right(self.ends, start)
        while index < len(self.starts) and self.starts[index] < end:
            found.append((max(self.starts[index], start), min(self.ends[index], end), self.labels[index]))
            index += 1
        return found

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


class Board:
    """The time taken while a plan is made, seen two ways.

    `busy` holds everything: unpinned chain work is placed around it. `claimed` holds only what the planner
    placed in priority order: an occurrence that overlaps it is suppressed. Pinned and finished work is in
    `busy` only, so it never pushes an event out (the two may overlap: that is what you chose)."""

    def __init__(self, tz: tzinfo) -> None:
        self.busy = Timeline(tz)
        self.claimed = Timeline(tz)

    @property
    def tz(self) -> tzinfo:
        return self.busy.tz

    def pin(
        self, start: datetime, end: datetime, draining: bool, limits: Limits, label: str, charge: bool = True
    ) -> None:
        """Take time you fixed (pinned or finished): it stays, whatever else is there."""
        self.busy.reserve(start, end, draining, limits, label, charge)

    def claim(
        self, start: datetime, end: datetime, draining: bool, limits: Limits, label: str, charge: bool = True
    ) -> None:
        """Take free time for something placed by priority (it is free in `claimed` by construction)."""
        self.busy.reserve(start, end, draining, limits, label, charge)
        self.claimed.add(start, end, label=label)
