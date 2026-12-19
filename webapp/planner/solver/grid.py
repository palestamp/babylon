"""Time as the chains see it: whole minutes, days, free gaps, and what is on them.

Minutes are counted from `Clock.origin`, so that they are cheap to compare; `Calendar` holds your events and the parts
placed so far, and answers one question: what is the first time in a gap that holds this much work (`fit`)?
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo

from .explain import minutes
from .problem import Limits, SeriesSpec
from .result import PartPlan
from .timeline import at_local, local_day

GRID = 5  # minutes: work starts on these
NEVER = 10**9  # later than any time, longer than any work


def on_grid(minute: int) -> int:
    return -(-minute // GRID) * GRID


class Clock:
    """Minutes from a midnight (UTC) before anything that matters, and the local days they are in."""

    def __init__(self, now: datetime, horizon: timedelta, tz: tzinfo) -> None:
        self.tz = tz
        first = local_day(now, tz) - timedelta(days=2)
        self.origin = datetime.combine(first - timedelta(days=1), time.min, UTC)
        self.days = [first + timedelta(days=n) for n in range(horizon.days + 6)]
        self.midnights = [self.minute(at_local(day, time.min, tz)) for day in self.days]

    def minute(self, moment: datetime) -> int:
        return (moment - self.origin) // timedelta(minutes=1)

    def minute_after(self, moment: datetime) -> int:
        return -((self.origin - moment) // timedelta(minutes=1))

    def moment(self, minute: int) -> datetime:
        return (self.origin + timedelta(minutes=minute)).astimezone(self.tz)

    def day(self, minute: int) -> int:
        """The index of the local day a minute is in (the first or last day for anything outside)."""
        return min(max(bisect_right(self.midnights, minute) - 1, 0), len(self.days) - 2)


@dataclass(eq=False)
class Piece:
    """A part with its time: held (finished, or placed by hand) or placed by us."""

    chain: int
    step: int
    start: int
    end: int
    draining: bool
    rest: int  # what it earns before the next draining block
    plan: PartPlan | None = None  # a held one, as you know it

    @property
    def length(self) -> int:
        return self.end - self.start

    @property
    def free_after(self) -> int:
        """When another draining block may start."""
        return self.end + self.rest if self.draining else self.end


@dataclass(frozen=True)
class Busy:
    """An event's time."""

    start: int
    end: int
    draining: bool
    rest: int
    series: int


@dataclass(frozen=True)
class Gap:
    """Free time on one day, within the hours of a chain's label."""

    day: int
    start: int
    end: int
    rested: int  # when the rest after the last draining event is over
    next_draining: int  # when the next draining event begins


class Calendar:
    """What takes time: your events, and the parts placed so far."""

    def __init__(self, at: Clock, limits: Limits, events: Iterable[Busy]) -> None:
        self.clock = at
        self.limits = limits
        self.most_rest = self.rest(NEVER)
        self.events = sorted(events, key=lambda event: (event.start, event.end))
        self.pieces: dict[int, list[Piece]] = defaultdict(list)  # day -> the parts that matter on it
        self.load: dict[int, int] = defaultdict(int)  # day -> minutes of draining work
        self._gaps: dict[tuple[str, time | None, time | None], list[Gap]] = {}

    def rest(self, length: int) -> int:
        """What a draining block of this length earns before the next one."""
        return minutes(self.limits.rest_for(timedelta(minutes=min(length, 24 * 60))))

    def _days(self, piece: Piece, margin: int) -> range:
        return range(self.clock.day(piece.start - margin), self.clock.day(piece.end + margin) + 1)

    def add(self, piece: Piece, sign: int = 1) -> None:
        for day in self._days(piece, self.most_rest):
            if sign > 0:
                self.pieces[day].append(piece)
            else:
                self.pieces[day].remove(piece)
        if piece.draining:
            midnights = self.clock.midnights
            for day in self._days(piece, 0):
                on_day = min(piece.end, midnights[day + 1]) - max(piece.start, midnights[day])
                self.load[day] += sign * max(0, on_day)

    def remove(self, piece: Piece) -> None:
        self.add(piece, -1)

    def gaps(self, series: SeriesSpec) -> list[Gap]:
        """The intervals with the chain's label: free time, on its own days and hours if it has them."""
        key = (series.allowed_weekdays, series.window_start, series.window_end)
        if key not in self._gaps:
            self._gaps[key] = list(self._find_gaps(*key))
        return self._gaps[key]

    def _find_gaps(self, days: str, opens_at: time | None, closes_at: time | None) -> Iterator[Gap]:
        at, events = self.clock, self.events
        starts = [event.start for event in events]
        draining = [event.start for event in events if event.draining]
        rested = [0]  # after the first n events
        for event in events:
            rested.append(max(rested[-1], event.end + event.rest if event.draining else 0))
        first = 0
        for index, day in enumerate(at.days[:-1]):
            midnight = at.midnights[index + 1]
            opens = at.minute(at_local(day, opens_at, at.tz)) if opens_at else at.midnights[index]
            closes = at.minute(at_local(day, closes_at, at.tz)) if closes_at else midnight
            cursor = opens if str(day.weekday()) in days else closes
            today = [(event.start, event.end) for event in events[first : bisect_left(starts, closes)]]
            for start, end in [*today, (closes, closes)]:
                if cursor < start:
                    after = bisect_left(draining, start)
                    upcoming = draining[after] if after < len(draining) else NEVER
                    yield Gap(index, cursor, start, rested[bisect_left(starts, cursor)], upcoming)
                cursor = max(cursor, end)
            while first < len(events) and events[first].end <= midnight:
                first += 1

    def fit(self, gap: Gap, draining: bool, not_before: int, shortest: int, longest: int) -> tuple[int, int] | None:
        """The first time in a gap that holds `shortest`, and how much of `longest` fits there."""
        start = on_grid(max(gap.start, not_before, gap.rested if draining else 0))
        near = self.pieces.get(gap.day, [])
        while start + shortest <= gap.end:
            behind = max((self._free(p, draining) for p in near if p.start <= start), default=0)
            if behind > start:
                start = on_grid(behind)
                continue
            ahead = [p for p in near if p.start > start]
            end = min([gap.end, start + longest, *(p.start for p in ahead)])
            if draining:
                tired = min([gap.next_draining, *(p.start for p in ahead if p.draining)])
                while end - start >= shortest and end + self.rest(end - start) > tired:
                    end -= GRID
            if end < start + longest:
                end = start + (end - start) // GRID * GRID
            if end - start >= shortest:
                return start, end - start
            if not ahead:
                return None
            start = on_grid(min(self._free(p, draining) for p in ahead if p.start == min(q.start for q in ahead)))
        return None

    @staticmethod
    def _free(piece: Piece, draining: bool) -> int:
        return piece.free_after if draining else piece.end


def replace_piece(piece: Piece, start: int, end: int, rest: int) -> Piece:
    """Another part of the same step."""
    return Piece(piece.chain, piece.step, start, end, piece.draining, rest)


def clash(a: Piece, b: Piece) -> bool:
    """They overlap, or are both draining without the rest between them."""
    first, second = sorted((a, b), key=lambda p: p.start)
    return second.start < (first.free_after if second.draining else first.end)
