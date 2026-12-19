"""The time already taken while a plan is made, and the local-time arithmetic around it."""

import math
from bisect import bisect_right
from datetime import UTC, date, datetime, time, tzinfo

from .problem import SLOT_SECONDS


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


class Claimed:
    """The time events hold, in the order of their priority: what another one finds taken. No two stretches overlap."""

    def __init__(self, tz: tzinfo) -> None:
        self.tz = tz
        self.starts: list[datetime] = []
        self.ends: list[datetime] = []
        self.labels: list[str] = []

    def add(self, start: datetime, end: datetime, label: str) -> None:
        index = bisect_right(self.starts, start)
        self.starts.insert(index, start)
        self.ends.insert(index, end)
        self.labels.insert(index, label)

    def within(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime, str]]:
        """The taken stretches inside [start, end), clipped to it, with what holds each."""
        found = []
        index = bisect_right(self.ends, start)
        while index < len(self.starts) and self.starts[index] < end:
            found.append((max(self.starts[index], start), min(self.ends[index], end), self.labels[index]))
            index += 1
        return found
