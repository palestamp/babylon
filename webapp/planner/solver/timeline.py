"""The time already taken while a plan is made, and the local-time arithmetic around it."""

import math
from bisect import bisect_left, bisect_right, insort
from datetime import UTC, date, datetime, time, tzinfo
from operator import itemgetter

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
        self.taken: list[tuple[datetime, datetime, str]] = []  # (start, end, what holds it), in order

    def add(self, start: datetime, end: datetime, label: str) -> None:
        insort(self.taken, (start, end, label), key=itemgetter(0))

    def within(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime, str]]:
        """The taken stretches inside [start, end), clipped to it, with what holds each."""
        first = bisect_right(self.taken, start, key=itemgetter(1))
        last = bisect_left(self.taken, end, key=itemgetter(0))
        return [(max(begin, start), min(stop, end), label) for begin, stop, label in self.taken[first:last]]
