"""One way to lay out a chain's work: in order, each piece at the first time it may have. `chains.Server` decides how
tiring each day may be, and lays the chain out again until that is right."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby

from .cuts import Cut, Sizes, choose, ways_on
from .grid import GRID, NEVER, Calendar, Gap, Piece
from .problem import SeriesSpec, StepSpec


@dataclass(frozen=True)
class Task:
    """What is left to place of one step."""

    step: StepSpec
    number: int
    left: int
    smallest: int  # the shortest piece it may be cut into
    begins: int  # not before this: the step's own dates, and the held work of the steps before it
    ends: int  # held work of a later step, or of a chain that waits for this one, begins here
    due: int


@dataclass
class Laid:
    """One way to lay out a chain's work."""

    pieces: list[Piece] = field(default_factory=list)
    squeezed: dict[int, int] = field(default_factory=dict)  # step -> minutes that don't fit before held work
    full: int = 0  # nothing else goes before this: work that has to come first doesn't fit there
    unplaced: set[int] = field(default_factory=set)  # steps that don't fit at all
    missed: list[tuple[int, int]] = field(default_factory=list)  # (the time that was missed, the number of the step)
    refused: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    # ^ day -> how tiring it had to be for one piece more, when that piece would begin, and the number of its step
    missing: int = 0  # minutes of work without a place
    late: int = 0  # minutes of work after its deadline

    @property
    def lost(self) -> int:
        """Minutes of work that aren't where they have to be. (Late is better than without a place.)"""
        return self.late + 2 * self.missing

    @property
    def score(self) -> tuple[int, int, int, int]:
        """Smaller is better."""
        return self.missing, len(self.unplaced), len(self.missed), self.late


@dataclass(frozen=True)
class Bounds:
    """What every chain has to keep to."""

    max_part: int
    daily: int  # the most draining work in one day
    horizon: int
    days: Mapping[int, int] = field(default_factory=dict)  # day -> its own budget, where it has one

    def energy(self, day: int) -> int:
        """The most draining work on this day."""
        return self.days.get(day, self.daily)

    def capacity(self, day: int, draining: bool, load: int) -> int:
        """The longest part allowed given the block limit and the day's remaining energy."""
        return min(self.max_part, self.energy(day) - load) if draining else self.max_part

    def shortest(self, left: int, minimum: int) -> int:
        """Even with the most parts possible, the rest must fit in the remaining blocks."""
        count = left // minimum
        if count == 1:
            return left
        if left > count * self.max_part:
            return minimum  # no complete split exists, so place what we can
        return max(minimum, left - (count - 1) * self.max_part)

    def cut(self, left: int, length: int, minimum: int) -> int:
        """Leave at least the minimum for each block still needed, e.g. 150 at 50–60 must be 50+50+50."""
        remaining = -(-(left - length) // self.max_part)
        if left > (left // minimum) * self.max_part:
            return length  # no complete split exists, so take as much as fits
        return min(length, left - remaining * minimum)


type Days = dict[tuple[int, int, int], dict[int, Cut]]  # a day, from and until when -> what it can hold


class Layout:
    """Lays out the work of one chain, when days may be as tiring as `allowed` says (the others stay light) and the
    steps up to number `hurry` may go on any day. The steps in `recut` may be cut in any way that gets them
    done; it keeps what their days can hold, which stays the same as long as the calendar does."""

    def __init__(
        self,
        calendar: Calendar,
        bounds: Bounds,
        series: SeriesSpec,
        *,
        light_days: bool,
        held: Iterable[Piece],
        allowed: Mapping[int, int],
        hurry: int,
        recut: Mapping[int, Days],
    ) -> None:
        self.calendar, self.bounds, self.series = calendar, bounds, series
        self.light_days, self.allowed, self.hurry, self.recut = light_days, allowed, hurry, recut
        self.gaps = calendar.gaps(series)
        self.laid = Laid()
        self.after = 0  # when the work so far is over
        self.added: dict[int, int] = defaultdict(int)  # day -> work laid out so far
        if light_days and not series.draining:  # a spread chain only counts its own work
            for piece in held:
                self.added[calendar.clock.day(piece.start)] += piece.length

    def lay_out(self, tasks: Sequence[Task]) -> Laid:
        laid = self.laid
        for task in tasks:
            if laid.unplaced:
                laid.unplaced.add(task.step.id)
                laid.missing += task.left
            elif laid.full and laid.full >= task.ends:
                # work in front of this has no place before the same held work
                laid.squeezed[task.step.id] = task.left
                laid.missing += task.left
            elif left := self._place(task):
                self._give_up(task, left)
        return laid

    def _place(self, task: Task) -> int:
        """Give the work of a step its time; returns the minutes that found none."""
        pieces = list(self._pieces(task))
        left = task.left - sum(p.length for p in pieces)
        failed = left or pieces[-1].end > task.due
        if failed and task.number in self.recut and (better := self._recut(task, unplaced=left > 0)):
            pieces, left = better, 0
        for piece in pieces:
            self.laid.pieces.append(piece)
            self.added[self.calendar.clock.day(piece.start)] += piece.length
            self.after = piece.free_after
            if piece.end > task.due:
                self.laid.late += piece.length
        if not left and pieces[-1].end > task.due:
            self.laid.missed.append((task.due, task.number))
        return left

    def _pieces(self, task: Task) -> Iterator[Piece]:
        """The longest part that fits, each time at the first time it may have."""
        begins, left = self._begins(task), task.left
        day, added = -1, 0
        for gap in self._gaps(begins, task.ends):
            if gap.day != day:
                day, added = gap.day, self.added[gap.day]
            while left and (spot := self._spot(task, gap, begins, left, added)):
                start, length = spot
                piece = self._piece(task, start, length)
                yield piece
                begins = piece.free_after
                left, added = left - length, added + length

    def _begins(self, task: Task) -> int:
        return max(self.after, task.begins, self.laid.full)

    def _gaps(self, begins: int, until: int) -> Iterator[Gap]:
        for gap in self.gaps[bisect_right(self.gaps, begins, key=lambda gap: gap.end) :]:
            if gap.start >= until:
                return
            yield gap

    def _piece(self, task: Task, start: int, length: int) -> Piece:
        series = self.series
        return Piece(series.id, task.step.id, start, start + length, series.draining, self.calendar.rest(length))

    def _load(self, day: int) -> int:
        """How tiring a day is without the step that is being placed."""
        return (self.calendar.load.get(day, 0) if self.series.draining else 0) + self.added[day]

    def _is_light(self, task: Task) -> bool:
        return self.light_days and task.number > self.hurry

    def _spot(self, task: Task, gap: Gap, begins: int, left: int, added: int) -> tuple[int, int] | None:
        """Where the next piece of a step goes in this gap, and how long it is."""
        calendar, draining = self.calendar, self.series.draining
        shortest = self.bounds.shortest(left, task.smallest)
        load = (calendar.load.get(gap.day, 0) if draining else 0) + added
        longest = min(left, self.bounds.capacity(gap.day, draining, load), task.ends - max(begins, gap.start))
        if longest < shortest:
            return None
        if self._is_light(task):
            light = max(self.allowed.get(gap.day, 0), task.smallest if load else shortest)
            if light - load < shortest:
                self._refuse(task, gap, begins, shortest, load)
                return None
            longest = min(longest, light - load)
        spot = calendar.fit(gap, draining, begins, shortest, longest)
        if spot is None or spot[0] + shortest > task.ends:
            return None
        start, length = spot
        return start, self.bounds.cut(left, min(length, task.ends - start), task.smallest)

    # --- another way to cut a step

    def _recut(self, task: Task, *, unplaced: bool) -> list[Piece]:
        """The longest part first can leave a rest that fits nowhere, or only after the deadline. So look for another
        way to cut the whole step: on time, on days that are no heavier than that needs; or else, when some of it is
        `unplaced`, as soon as possible."""
        if task.left < 2 * task.smallest:
            return []
        on_time = min(task.due, task.ends)
        found = choose(self._days(task, on_time), self._most(task, on_time), task.left)
        if found and self._is_light(task):
            days = list(self._days(task, on_time))
            levels = range(
                task.smallest, max(self._load(day) for day, _ in self._by_day(task, on_time)) + task.left, GRID
            )

            def on_days_of(level: int) -> list[Cut]:
                return choose(days, self._most(task, on_time, level), task.left)

            lightest = bisect_left(levels, True, key=lambda level: bool(on_days_of(level)))
            if lightest < len(levels):
                found = on_days_of(levels[lightest])
        if not found and unplaced and on_time < task.ends:
            found = choose(self._days(task, task.ends), self._most(task, task.ends), task.left)
        return [self._piece(task, start, length) for cut in found for start, length in cut.spots()]

    def _by_day(self, task: Task, until: int) -> Iterator[tuple[int, list[Gap]]]:
        for day, gaps in groupby(self._gaps(self._begins(task), until), key=lambda gap: gap.day):
            yield day, list(gaps)

    def _days(self, task: Task, until: int) -> Iterator[dict[int, Cut]]:
        """What each day can hold of a step, as if it had no other limit than its energy."""
        known, draining = self.recut[task.number], self.series.draining
        begins = self._begins(task)
        for day, gaps in self._by_day(task, until):
            start, end = max(begins, gaps[0].start), min(until, gaps[-1].end)
            if (day, start, end) not in known:
                energy = self.bounds.energy(day) - self.calendar.load.get(day, 0) if draining else NEVER
                sizes = Sizes(task.smallest, min(task.left, self.bounds.max_part), min(task.left, energy))
                known[day, start, end] = ways_on(self.calendar, draining, gaps, start, end, sizes)
            yield known[day, start, end]
            if draining:  # (the days are looked at one by one, so rest may be needed for a part that isn't there)
                begins = max(begins, gaps[-1].end + self.calendar.most_rest)

    def _most(self, task: Task, until: int, level: int = NEVER) -> list[int]:
        """How much each day may hold, when none gets more tiring than `level` (or than it may be already)."""
        most = []
        for day, _ in self._by_day(task, until):
            load, limit = self._load(day), max(level, self.allowed.get(day, 0))
            limit = min(limit, self.bounds.energy(day)) if self.series.draining else limit
            most.append(limit - load)
        return most

    def _refuse(self, task: Task, gap: Gap, begins: int, shortest: int, load: int) -> None:
        """This day is tiring enough: remember what one piece more would make of it."""
        if gap.day in self.laid.refused:
            return
        spot = self.calendar.fit(gap, self.series.draining, begins, shortest, shortest)
        if spot is not None and spot[0] + shortest <= task.ends:
            self.laid.refused[gap.day] = (load + shortest, spot[0], task.number)

    def _give_up(self, task: Task, left: int) -> None:
        """Work that found no time: it doesn't fit before held work, or nowhere at all."""
        laid = self.laid
        laid.missed.append((task.ends, task.number))
        laid.missing += left
        if task.ends < self.bounds.horizon:
            laid.squeezed[task.step.id] = left
            laid.full = max(laid.full, task.ends)
        else:
            laid.unplaced.add(task.step.id)
