"""One way to lay out a chain's work: in order, each piece at the first time it may have. `chains.Server` decides how
tiring each day may be, and lays the chain out again until that is right."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from heapq import heappop, heappush

from .grid import GRID, Calendar, Gap, Piece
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


class Layout:
    """Lays out the work of one chain, when days may be as tiring as `allowed` says (the others stay light) and the
    steps up to number `hurry` may go on any day."""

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
    ) -> None:
        self.calendar, self.bounds, self.series = calendar, bounds, series
        self.light_days, self.allowed, self.hurry = light_days, allowed, hurry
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
        # A remainder too large for the available gaps may fit after recutting earlier parts.
        # Keep the original partial plan unless a different cut finishes the step.
        if pieces and task.smallest < left < 2 * task.smallest and (better := self._recut(task)):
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

    def _recut(self, task: Task) -> list[Piece]:
        """Keep the largest gaps seen so far, up to the number of minimum parts the step can contain.
        Once they suffice, trim the latest ones first without leaving any part below the minimum."""
        count = task.left // task.smallest
        chosen: list[tuple[int, int, Piece]] = []
        total = 0
        for piece in self._pieces(task, flexible=True):
            heappush(chosen, (piece.length, -piece.start, piece))
            total += piece.length
            if len(chosen) > count:
                total -= heappop(chosen)[0]
            if total >= task.left:
                pieces = sorted((p for _, _, p in chosen), key=lambda p: p.start)
                for p in reversed(pieces):
                    trim = min(total - task.left, p.length - task.smallest)
                    p.end -= trim
                    p.rest = self.calendar.rest(p.length)
                    total -= trim
                    if total == task.left:
                        break
                return pieces
        return []

    def _pieces(self, task: Task, *, flexible: bool = False) -> Iterator[Piece]:
        """Try parts without committing them. A flexible pass measures each gap at its full usable length."""
        begins, left = max(self.after, task.begins, self.laid.full), task.left
        day, added = -1, 0
        for gap in self.gaps[bisect_right(self.gaps, begins, key=lambda gap: gap.end) :]:
            if not left or gap.start >= task.ends:
                break
            if gap.day != day:
                day, added = gap.day, self.added[gap.day]
            while left:
                spot = self._spot(task, gap, begins, left, added, flexible)
                if spot is None:
                    break
                start, length = spot
                if not flexible:
                    length = self.bounds.cut(left, length, task.smallest)
                    left -= length
                piece = Piece(
                    self.series.id,
                    task.step.id,
                    start,
                    start + length,
                    self.series.draining,
                    self.calendar.rest(length),
                )
                yield piece
                begins = piece.free_after
                added += length

    def _spot(self, task: Task, gap: Gap, begins: int, left: int, added: int, flexible: bool) -> tuple[int, int] | None:
        """Where the next piece of a step goes in this gap, and how long it is."""
        calendar, draining = self.calendar, self.series.draining
        shortest = task.smallest if flexible else self.bounds.shortest(left, task.smallest)
        load = (calendar.load.get(gap.day, 0) if draining else 0) + added
        longest = min(left, self.bounds.capacity(gap.day, draining, load), task.ends - max(begins, gap.start))
        if longest < shortest:
            return None
        if self.light_days and task.number > self.hurry:
            light = max(self.allowed.get(gap.day, 0), task.smallest if load else shortest)
            if light - load < shortest:
                if not flexible:
                    self._refuse(task, gap, begins, shortest, load)
                return None
            # A narrow window can grow by a few minutes even when another whole part cannot fit.
            # Let the usual light-day search decide which day can take those minutes.
            if flexible and light - load < longest and gap.day not in self.laid.refused:
                extra = min(longest, light - load + GRID)
                self._refuse(task, gap, begins, extra, load)
            longest = min(longest, light - load)
        spot = calendar.fit(gap, draining, begins, shortest, longest)
        if spot is None or spot[0] + shortest > task.ends:
            return None
        start, length = spot
        return start, min(length, task.ends - start)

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
