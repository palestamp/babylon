"""Other ways to cut a step, for when the longest part first leaves a rest that fits nowhere, or only too late.

Not every way is tried: `ways_on` finds what amounts of work a day can hold, with the best way to place each, and
`choose` which amounts add up to the step."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from heapq import heappop, heappush

from .grid import GRID, NEVER, Calendar, Gap


@dataclass(frozen=True)
class Cut:
    """Some parts on one day: the last of them, and those before it."""

    start: int
    length: int
    free: int  # when the next part may start
    parts: int = 0
    before: Cut | None = None

    def spots(self) -> list[tuple[int, int]]:
        """(start, length) of each part."""
        return [*(self.before.spots() if self.before else []), (self.start, self.length)] if self.length else []


@dataclass(frozen=True)
class Sizes:
    """How long a part may be, and how much work a day may hold."""

    shortest: int
    longest: int
    most: int


def ways_on(
    calendar: Calendar, draining: bool, gaps: Iterable[Gap], begins: int, until: int, sizes: Sizes
) -> dict[int, Cut]:
    """Minutes of work that fit on one day (in these gaps, between `begins` and `until`) -> the best way to place them:
    the one that is free again soonest, then the one with the fewest parts."""
    ways = {0: Cut(begins, 0, begins)}
    for gap in gaps:
        spots: dict[int, list[tuple[int, int, int]]] = {}  # free from -> where a part can go in this gap
        waiting = sorted(ways)  # the least work first: each part leads to more, so a gap can hold several
        while waiting:
            placed = heappop(waiting)
            cut = ways[placed]
            free = max(cut.free, gap.start)
            if free not in spots:
                spots[free] = list(_spots(calendar, draining, gap, free, until, sizes))
            for start, shortest, fits in spots[free]:
                for length in _lengths(shortest, min(fits, sizes.most - placed)):
                    after = start + length + (calendar.rest(length) if draining else 0)
                    total, known = placed + length, ways.get(placed + length)
                    if known is None:
                        heappush(waiting, total)
                    if known is None or (after, cut.parts + 1) < (known.free, known.parts):
                        ways[total] = Cut(start, length, after, cut.parts + 1, cut)
    return ways


def _spots(
    calendar: Calendar, draining: bool, gap: Gap, begins: int, until: int, sizes: Sizes
) -> Iterator[tuple[int, int, int]]:
    """Each start a part can have, with the shortest part that can't go sooner and the longest that fits."""
    shortest = sizes.shortest
    while shortest <= sizes.longest:
        spot = calendar.fit(gap, draining, begins, shortest, sizes.longest)
        if spot is None or spot[0] + shortest > until:
            return
        start, fits = spot[0], min(spot[1], until - spot[0])
        yield start, shortest, fits
        shortest += (fits - shortest) // GRID * GRID + GRID


def _lengths(shortest: int, longest: int) -> Iterator[int]:
    """Every 5 minutes, and the longest itself."""
    if shortest <= longest:
        yield from range(shortest, longest, GRID)
        yield longest


def choose(days: Iterable[Mapping[int, Cut]], most: Sequence[int] | None, work: int) -> list[Cut]:
    """What to do on each day to get exactly this much work done, on the soonest day and then at the soonest time, with
    the most of it on the first days; nothing if it can't be done. `most` is how much each day may hold."""
    everything = (1 << (work + 1)) - 1
    reached = [1]  # after each day: bit n is set when n minutes can be done by then
    seen: list[Mapping[int, Cut]] = []
    for number, ways in enumerate(days):
        limit = NEVER if most is None else max(0, most[number])  # (a day that is too full already gets nothing)
        allowed = {total: cut for total, cut in ways.items() if total <= limit}
        now = reached[-1]
        for total in allowed:
            now |= reached[-1] << total
        reached.append(now & everything)
        seen.append(allowed)
        if now >> work & 1:
            break
    else:
        return []
    left = work
    chosen: list[Cut] = []
    for ways, before in zip(reversed(seen), reversed(reached[:-1]), strict=True):
        possible = [total for total in ways if total <= left and before >> (left - total) & 1]
        last = not chosen
        total = min(possible, key=lambda total: ways[total].start + ways[total].length if last else total)
        chosen.append(ways[total])
        left -= total
    return chosen[::-1]
