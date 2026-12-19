"""Chains: their steps, cut into parts, in the time that is left around what you decided.

Written from `planner/how-it-works.md`. Events, finished work and what you placed by hand are on the calendar before
anything else, and stay. Then (`Server.place`):

1. **Chains go as they compete** (`competition`): the earliest deadline, then priority, then the older one. A chain goes
   after the chains it waits for, which are as urgent as it is.
2. **Each chain gets light days** (`serve`). Its work is laid out in order, each piece at the first time it may have, and
   a day takes a piece only if it isn't tiring yet. When a deadline (or something you placed) would be missed that way,
   the lightest day before it may take one piece more, and the work is laid out again. So days get heavier one piece at
   a time, and no more than the deadlines need. A step that is late all the same hurries, with the steps before it: it
   takes the first time there is, however tiring the day gets. So does work that isn't draining.
3. **Chains make room for each other** (`settle`): each is served again around all the others, until nothing changes.
   A chain that misses a deadline may go before chains that are late anyway, when that is no worse for them.
4. **Every part is looked at once more** (`polish`): it moves when there is a better place for it alone, or when a chain
   that goes after it can make way without being late or making a day heavier.

`planner/rules` judges the plans made here and shares no code with it: `test_rules_fuzz` holds the two against each other.
"""

import logging
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .explain import minutes, why_held
from .grid import NEVER, Busy, Calendar, Clock, Piece, clash, on_grid, replace_piece
from .problem import Inputs, StepSpec
from .result import Event, PartPlan

logger = logging.getLogger(__name__)

ROUNDS = 6  # how often chains are served again around each other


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


class Server:
    """Serves chains on one calendar."""

    def __init__(self, inputs: Inputs, events: Sequence[Event]) -> None:
        self.inputs = inputs
        self.clock = Clock(inputs.now, inputs.hi - inputs.now, inputs.tz)
        self.now = on_grid(self.clock.minute_after(inputs.now))
        self.horizon = self.clock.minute(inputs.hi)
        limits = inputs.limits
        self.max_part = minutes(limits.block) if limits.block else NEVER
        self.energy = minutes(limits.daily) if limits.daily else NEVER
        self.calendar = Calendar(
            self.clock,
            limits,
            [self._busy(event) for event in events if event.end > event.start],
        )
        self.steps = {pk: sorted(inputs.steps[pk], key=lambda s: s.position) for pk in inputs.chains}
        self.held = {step.id: self._held(step) for steps in self.steps.values() for step in steps}
        for pieces in self.held.values():
            for piece in pieces:
                self.calendar.add(piece)
        self.laid: dict[int, Laid] = {}
        self.rank = {pk: self._rank(pk) for pk in inputs.chains}
        self.order = self.competition()
        if limits.freeze > timedelta():
            for pk in self.order:
                self._freeze(pk)

    def place(self) -> None:
        """Give all work its time: see the module's docstring."""
        self.settle(self.order)
        self.polish(self.order)

    def _busy(self, event: Event) -> Busy:
        start, end = self.clock.minute(event.start), self.clock.minute_after(event.end)
        draining = self.inputs.series[event.series_id].draining
        rest = minutes(self.inputs.limits.rest_for(event.end - event.start)) if draining else 0
        return Busy(start, end, draining, rest, event.series_id)

    def _held(self, step: StepSpec) -> list[Piece]:
        """Finished work and what you placed by hand, exactly as it is."""
        own = self.inputs.parts.get(step.id, [])
        if step.done_at is not None:
            parts = [PartPlan(part.start, part.end, done=True, pk=part.id, pinned=part.pinned) for part in own]
            if not parts and step.start is not None and step.end is not None:
                parts = [PartPlan(step.start, step.end, done=True)]
        else:
            parts = [
                PartPlan(p.start, p.end, p.done_at is not None, p.id, p.pinned, why_held(p, self.inputs.limits))
                for p in own
                if p.done_at is not None or p.pinned
            ]
        return [self._hold(step, part) for part in parts]

    def _hold(self, step: StepSpec, part: PartPlan) -> Piece:
        at, drains = self.clock, self.inputs.series[step.series_id].draining
        start, end = at.minute(part.start), at.minute_after(part.end)
        rest = self.calendar.rest(end - start) if drains else 0
        return Piece(step.series_id, step.id, start, end, drains, rest, part)

    def _freeze(self, pk: int) -> None:
        """With a freeze horizon, parts that are about to begin keep their time too: in order, as long as all work
        before them is settled, and only where they could be placed today."""
        limits, now = self.inputs.limits, self.inputs.now
        gaps = self.calendar.gaps(self.inputs.series[pk])
        for task in self.tasks(pk, since=0):
            left = task.left
            follows = max([task.begins, *(p.end for s in self.steps[pk][: task.number] for p in self.held[s.id])])
            for part in self.inputs.parts.get(task.step.id, []):
                if part.done_at is not None or part.pinned:
                    continue
                piece = self._hold(task.step, PartPlan(part.start, part.end, pk=part.id, why=why_held(part, limits)))
                near = part.end > now and part.start < now + limits.freeze and not part.no_room
                if not near or piece.length > left or piece.start < follows or piece.end > min(task.ends, task.due):
                    return
                gap = next((gap for gap in gaps if gap.start <= piece.start and piece.end <= gap.end), None)
                fits = gap and self.calendar.fit(gap, piece.draining, piece.start, piece.length, piece.length)
                if not fits or fits[0] != piece.start:
                    return
                self.held[task.step.id].append(piece)
                self.calendar.add(piece)
                left, follows = left - piece.length, piece.end
            if left:
                return

    # --- what there is to place

    def due(self, step: StepSpec) -> int:
        dates = [d for d in (step.deadline, self.inputs.series[step.series_id].deadline) if d is not None]
        return self.clock.minute(min(dates)) if dates else NEVER

    def _minute(self, moment: datetime | None) -> int:
        return on_grid(self.clock.minute_after(moment)) if moment is not None else 0

    def _still_counts(self, piece: Piece) -> bool:
        """Work that others have to stay in front of: not what is finished and over."""
        return piece.end > self.now or (piece.plan is not None and not piece.plan.done)

    def tasks(self, pk: int, since: int | None = None) -> list[Task]:
        """What is left of each step; `since`: not before now, unless something else is asked for."""
        series = self.inputs.series[pk]
        now = self.now if since is None else since
        begins = max(now, self._minute(series.not_before), *(self.end_of(need) for need in self.inputs.waits[pk]), 0)
        followers = [chain for chain, needs in self.inputs.waits.items() if pk in needs]
        waiting = [piece.start for chain in followers for piece in self._placed(chain) if self._still_counts(piece)]
        found = []
        for number, step in enumerate(self.steps[pk]):
            held = self.held[step.id]
            left = max(0, step.duration_minutes - sum(piece.length for piece in held))
            if step.done_at is None and left:
                later = [
                    p.start for s in self.steps[pk][number + 1 :] for p in self.held[s.id] if self._still_counts(p)
                ]
                shortest = min(step.min_part_minutes, self.max_part) if step.splittable else step.duration_minutes
                own = max(self._minute(step.not_before), self._minute(step.pinned_not_before))
                ends = min([self.horizon, *waiting, *later])
                found.append(Task(step, number, left, min(shortest, left), max(begins, own), ends, self.due(step)))
            begins = max([begins, *(piece.end for piece in held)])
        return found

    def _placed(self, pk: int) -> list[Piece]:
        held = [piece for step in self.steps[pk] for piece in self.held[step.id]]
        return held + (self.laid[pk].pieces if pk in self.laid else [])

    def end_of(self, pk: int) -> int:
        full = self.laid[pk].full if pk in self.laid else 0
        return max([full, *(piece.end for piece in self._placed(pk))])

    def time_before(self, pk: int, deadline: int) -> tuple[int, int]:
        """How much work a chain still has, and how much time it could use for it before its deadline."""
        series, tasks = self.inputs.series[pk], self.tasks(pk)
        todo = sum(task.left for task in tasks)
        needs = [self.end_of(need) for need in self.inputs.waits[pk]]
        begins = max([self.now, self._minute(series.not_before), *needs])
        own = {id(piece) for piece in self.laid[pk].pieces}
        free: dict[int, int] = defaultdict(int)
        for gap in self.calendar.gaps(series):
            cursor = max(gap.start, begins, gap.rested if series.draining else 0)
            until = min(gap.end, deadline)
            near = [p for p in self.calendar.pieces.get(gap.day, []) if id(p) not in own]
            for piece in sorted(near, key=lambda p: p.start):
                free[gap.day] += max(0, min(piece.start, until) - cursor)
                cursor = max(cursor, piece.free_after if series.draining else piece.end)
            free[gap.day] += max(0, until - cursor)
        if series.draining:
            mine: dict[int, int] = defaultdict(int)
            for piece in self.laid[pk].pieces:
                mine[self.clock.day(piece.start)] += piece.length
            for day, time in free.items():
                free[day] = min(time, max(0, self.energy - self.calendar.load.get(day, 0) + mine[day]))
        return todo, sum(free.values())

    # --- placing it

    def serve(self, pk: int) -> Laid:
        """The lightest days that still meet the deadlines: see the module's docstring."""
        tasks = self.tasks(pk)
        if any(need in self.laid and self.laid[need].unplaced for need in self.inputs.waits[pk]):
            return Laid(unplaced={step.id for step in self.steps[pk] if step.done_at is None})
        allowed: dict[int, int] = {}  # day -> how tiring it may be
        hopeless: set[tuple[int, int]] = set()  # what heavier days don't help
        hurry = -1  # the steps up to this number can't all be on time: no more light days for them
        laid = self._lay_out(pk, tasks, allowed, hurry)
        while missed := sorted(miss for miss in laid.missed if miss not in hopeless):
            until, number = missed[0]
            helped = self._heavier(pk, tasks, allowed, laid, until, number, hurry)
            if helped is None:
                hopeless.add(missed[0])
                late = self._late_steps(pk, laid)
                if number > hurry and any(task.number == number and task.step.id in late for task in tasks):
                    hurry = number
                    laid = self._lay_out(pk, tasks, allowed, hurry)
            else:
                allowed, laid = helped
        for day in sorted(allowed, key=lambda day: -allowed[day]):  # a day that needn't be heavier after all
            lighter = {other: load for other, load in allowed.items() if other != day}
            without = self._lay_out(pk, tasks, lighter, hurry)
            if without.score <= laid.score:
                allowed, laid = lighter, without
        return laid

    def _heavier(
        self, pk: int, tasks: list[Task], allowed: dict[int, int], laid: Laid, until: int, number: int, hurry: int
    ) -> tuple[dict[int, int], Laid] | None:
        """Let the lightest day before a missed time take one piece more, and one more, until less work is missed."""
        allowed, before = dict(allowed), laid.lost
        while laid.lost >= before:
            lighter = [
                (load, day) for day, (load, start, step) in laid.refused.items() if start < until and step <= number
            ]
            if not lighter:
                return None
            load, day = min(lighter)
            allowed[day] = load
            laid = self._lay_out(pk, tasks, allowed, hurry)
        return allowed, laid

    def _late_steps(self, pk: int, laid: Laid) -> set[int]:
        dues = {step.id: self.due(step) for step in self.steps[pk]}
        return {piece.step for piece in laid.pieces if piece.end > dues[piece.step]}

    def hurries(self, piece: Piece, tasks: dict[int, Task]) -> bool:
        """Its step is late, or a later one."""
        number = tasks[piece.step].number
        return any(tasks[step].number >= number for step in self._late_steps(piece.chain, self.laid[piece.chain]))

    def _lay_out(self, pk: int, tasks: list[Task], allowed: dict[int, int], hurry: int) -> Laid:
        """All work of a chain in order, each piece at the first time it may have."""
        series, calendar = self.inputs.series[pk], self.calendar
        gaps = calendar.gaps(series)
        ends = [gap.end for gap in gaps]
        laid = Laid()
        counts = series.draining or self.is_spread(pk)
        added: dict[int, int] = defaultdict(int)  # day -> work laid out so far
        if counts and not series.draining:  # a spread chain only counts its own work
            for held in (piece for step in self.steps[pk] for piece in self.held[step.id]):
                added[self.clock.day(held.start)] += held.length
        after = 0  # when the work so far is over
        for task in tasks:
            if laid.unplaced:
                laid.unplaced.add(task.step.id)
                laid.missing += task.left
                continue
            if laid.full and laid.full >= task.ends:  # work in front of this has no place before the same held work
                laid.squeezed[task.step.id] = task.left
                laid.missing += task.left
                continue
            # something matters later on: a deadline, or held work
            matters = max((t.due for t in tasks[tasks.index(task) :] if t.due < NEVER), default=0)
            matters = max(matters, task.ends)
            begins = max(after, task.begins, laid.full)
            left = task.left
            for gap in gaps[bisect_right(ends, begins) :]:
                if not left or gap.start >= task.ends:
                    break
                while left:
                    shortest = left if left < 2 * task.smallest else task.smallest
                    longest = min(left, self.max_part, task.ends - max(begins, gap.start))
                    load = (calendar.load.get(gap.day, 0) if series.draining else 0) + added[gap.day]
                    if counts and task.number <= hurry:
                        longest = min(longest, self.energy - load) if series.draining else longest
                    elif counts:
                        light = max(allowed.get(gap.day, 0), task.smallest if load else shortest)
                        longest = min(longest, self.energy - load) if series.draining else longest
                        if longest < shortest:
                            break
                        if light - load < shortest:
                            if gap.day not in laid.refused and gap.start < matters:
                                spot = calendar.fit(gap, series.draining, begins, shortest, shortest)
                                if spot is not None and spot[0] + shortest <= task.ends:
                                    laid.refused[gap.day] = (load + shortest, spot[0], task.number)
                            break
                        longest = min(longest, light - load)
                    if longest < shortest:
                        break
                    spot = calendar.fit(gap, series.draining, begins, shortest, longest)
                    if spot is None or spot[0] + shortest > task.ends:
                        break
                    start, length = spot
                    length = min(length, task.ends - start)
                    if 0 < left - length < task.smallest:
                        length = left - task.smallest  # leave a piece that may stand alone
                    piece = Piece(pk, task.step.id, start, start + length, series.draining, calendar.rest(length))
                    laid.pieces.append(piece)
                    added[gap.day] += length
                    left -= length
                    begins = piece.free_after
                    after = begins
                    if piece.end > task.due:
                        laid.late += length
                        if not left:
                            laid.missed.append((task.due, task.number))
            if left:
                laid.missed.append((task.ends, task.number))
                laid.missing += left
                if task.ends < self.horizon:
                    laid.squeezed[task.step.id] = left
                    laid.full = max(laid.full, task.ends)
                else:
                    laid.unplaced.add(task.step.id)
        return laid

    def put(self, pk: int, laid: Laid | None) -> None:
        """Make this how the chain is laid out."""
        for piece in self.laid[pk].pieces if pk in self.laid else []:
            self.calendar.remove(piece)
        if laid is None:
            self.laid.pop(pk, None)
            return
        self.laid[pk] = laid
        for piece in laid.pieces:
            self.calendar.add(piece)

    def settle(self, order: list[int]) -> None:
        """Serve all chains, and again around each other until nothing changes."""
        for pk in self.inputs.chains:
            self.put(pk, None)
        for pk in order:
            self.put(pk, self.serve(pk))
        for _ in range(ROUNDS):
            changed = False
            for pk in order:
                before = self.laid[pk]
                self.put(pk, Laid())
                after = self.serve(pk)
                same = [(p.start, p.end) for p in after.pieces] == [(p.start, p.end) for p in before.pieces]
                better = after.score <= before.score and not same
                self.put(pk, after if better else before)
                changed |= better
            if not changed:
                break
        for pk in order:
            if self._late_steps(pk, self.laid[pk]):
                self._go_before_late(pk, order)

    def _go_before_late(self, pk: int, order: list[int]) -> None:
        """Serve a chain before those that are late anyway, if that helps it and is no worse for them."""
        waits = self.inputs.waits
        late = [
            other
            for other in order[: order.index(pk)]
            if self._late_steps(other, self.laid[other]) and other not in waits[pk] and pk not in waits[other]
        ]
        for aside in filter(None, [late, *([other] for other in late if len(late) > 1)]):
            before = {each: self.laid[each] for each in [pk, *aside]}
            for each in before:
                self.put(each, Laid())
            for each in before:
                self.put(each, self.serve(each))
            worse = any(self.laid[each].score > before[each].score for each in aside)
            if not worse and self.laid[pk].score < before[pk].score:
                return
            for each in before:  # (all away first: they may have each other's time)
                self.put(each, Laid())
            for each, laid in before.items():
                self.put(each, laid)

    # --- one part at a time

    def is_spread(self, pk: int) -> bool:
        series = self.inputs.series[pk]
        return series.spread and series.deadline is not None

    def polish(self, order: list[int]) -> None:
        """Give single parts a better place, until none has one: see `_improve`."""
        for _ in range(ROUNDS):
            moved = False
            for pk in order:
                tasks = {task.step.id: task for task in self.tasks(pk)}
                calm = not self.inputs.series[pk].draining
                if calm and self.is_spread(pk):
                    continue  # its days are light because you asked for it, not because it is tiring
                for piece in sorted(self.laid[pk].pieces, key=lambda p: p.start):
                    moved |= self._improve(piece, tasks)
            if not moved:
                return

    def _improve(self, piece: Piece, tasks: dict[int, Task]) -> bool:
        """Move a part to a place that is better (in time, then on a lighter day, then sooner), or only a smallest piece
        of it to a lighter day, or let a chain that goes after this one make way for it."""
        hurries = self.hurries(piece, tasks)
        now = self._worth(piece, tasks, hurries)
        self.calendar.remove(piece)
        free = [spot for spot in self._spots(piece, tasks, piece.length, hurries) if spot < now]
        if free:
            self._put_at(piece, min(free))
            return True
        self.calendar.add(piece)
        smallest = tasks[piece.step].smallest
        if piece.draining and piece.length >= 2 * smallest and now[1]:
            self._resize(piece, -smallest)
            lighter = [spot for spot in self._spots(piece, tasks, smallest, hurries) if spot[:2] < now[:2]]
            if lighter:
                start = min(lighter)[2]
                crumb = replace_piece(piece, start, start + smallest, self.calendar.rest(smallest))
                self.laid[piece.chain].pieces.append(crumb)
                self.calendar.add(crumb)
                self._in_sequence(piece.chain)
                return True
            self._resize(piece, smallest)
        return self._take(piece, tasks, now, hurries)

    def _take(self, piece: Piece, tasks: dict[int, Task], now: tuple[bool, int, int], hurries: bool) -> bool:
        """Take time from other chains, if what is there has another place just as good: from those that go after this
        one, and to be on time also from work that is late anyway."""
        behind, late = [], []
        for pk, laid in self.laid.items():
            if pk == piece.chain or pk in self.inputs.waits[piece.chain]:
                continue
            if self.rank[pk] > self.rank[piece.chain]:
                behind += laid.pieces
            elif now[0]:
                dues = {step.id: self.due(step) for step in self.steps[pk]}
                late += [q for q in laid.pieces if q.end > dues[q.step]]
        if late and self._take_from([*behind, *late], piece, tasks, (False, NEVER, 0), hurries):
            return True
        return bool(behind) and self._take_from(behind, piece, tasks, now, hurries)

    def _take_from(
        self, behind: list[Piece], piece: Piece, tasks: dict[int, Task], now: tuple[bool, int, int], hurries: bool
    ) -> bool:
        """Take a place that is better than `now` from these parts."""
        for each in [piece, *behind]:
            self.calendar.remove(each)
        wanted = sorted(spot for spot in self._spots(piece, tasks, piece.length, hurries, every=behind) if spot < now)
        for each in [piece, *behind]:
            self.calendar.add(each)
        loads = dict(self.calendar.load)
        for spot in wanted:
            moved = [(piece, piece.start)]
            self._shift(piece, spot[2])
            day = self.clock.day(piece.start)
            fits = all(self._make_way(q, loads, moved, hurries) for q in [q for q in behind if clash(q, piece)])
            if fits and piece.draining:
                for q in [q for q in behind if q.draining and self.clock.day(q.start) == day]:
                    if self._is_better(piece, tasks, now, hurries):
                        break
                    self._make_way(q, loads, moved, hurries, leave=day)
            if fits and self._is_better(piece, tasks, now, hurries):
                for pk in {q.chain for q, _ in moved}:
                    self._in_sequence(pk)
                return True
            for each, start in reversed(moved):
                self._shift(each, start)
        return False

    def _is_better(self, piece: Piece, tasks: dict[int, Task], now: tuple[bool, int, int], hurries: bool) -> bool:
        tired = piece.draining and self.calendar.load[self.clock.day(piece.start)] > self.energy
        return not tired and self._worth(piece, tasks, hurries) < now

    def _make_way(
        self,
        piece: Piece,
        loads: dict[int, int],
        moved: list[tuple[Piece, int]],
        for_late: bool,
        leave: int | None = None,
    ) -> bool:
        """Move a part out of the way (or off the day `leave`), if it has a place that is in time and makes no day more
        tiring than it was (which only late work may do, for other late work)."""
        tasks = {task.step.id: task for task in self.tasks(piece.chain)}
        late = piece.end > tasks[piece.step].due
        hurries = for_late and self.hurries(piece, tasks)
        self.calendar.remove(piece)
        places = [
            place
            for place in self._spots(piece, tasks, piece.length, hurries, every=[])
            if place[0] <= late
            and place[1] <= loads.get(self.clock.day(place[2]), 0)
            and self.clock.day(place[2]) != leave
        ]
        self.calendar.add(piece)
        if places:
            moved.append((piece, piece.start))
            self._shift(piece, min(places)[2])
        return bool(places)

    def _heavy(self, start: int, task: Task, length: int) -> int:
        """How tiring the day is with this much more on it; a day with one smallest piece never is."""
        load = self.calendar.load.get(self.clock.day(start), 0) + length
        return load if load > task.smallest else 0

    def _worth(self, piece: Piece, tasks: dict[int, Task], hurries: bool) -> tuple[bool, int, int]:
        """(Late, how tiring its day is unless it hurries, when it starts): smaller is better."""
        task = tasks[piece.step]
        heavy = self._heavy(piece.start, task, 0) if piece.draining and not hurries else 0
        return piece.end > task.due, heavy, piece.start

    def _spots(
        self, piece: Piece, tasks: dict[int, Task], length: int, hurries: bool, every: list[Piece] | None = None
    ) -> Iterator[tuple[bool, int, int]]:
        """Where else work of this length could go, and what each place is worth: up to the first that no later one
        beats, or every one (also those right after the parts in `every`). It may go past later work of the same length,
        which then moves up (`_in_sequence`)."""
        task = tasks[piece.step]
        own = [p for p in self.laid[piece.chain].pieces if p is not piece]
        before = [p.end for p in own if tasks[p.step].number < task.number]
        # nothing goes before held work that earlier work has no place before
        squeezed = self.laid[piece.chain].squeezed
        before += [tasks[step].ends for step in squeezed if tasks[step].number < task.number]
        begins = max([task.begins, *before])
        later = sorted((p for p in own if tasks[p.step].number > task.number), key=lambda p: p.start)
        until = task.ends
        for p in later:
            if p.length != length:
                until = min(until, p.start)
                break
        gaps = self.calendar.gaps(self.inputs.series[piece.chain])
        for gap in gaps[bisect_right(gaps, begins, key=lambda gap: gap.end) :]:
            if gap.start >= until:
                return
            load = self.calendar.load.get(gap.day, 0)
            if piece.draining and load + length > self.energy:
                continue
            behind = [
                p.free_after if piece.draining else p.end for p in every or [] if gap.start < p.free_after < gap.end
            ]
            starts = set()
            for after in [begins, *(max(begins, minute) for minute in behind)]:
                spot = self.calendar.fit(gap, piece.draining, after, length, length)
                if spot is not None and spot[0] + length <= until:
                    starts.add(spot[0])
            if not starts:
                continue
            heavy = self._heavy(min(starts), task, length) if piece.draining and not hurries else 0
            for start in sorted(starts):
                passed = [tasks[p.step].due for p in later if p.start < start + length]
                if passed and start + length > min(task.due, *passed):
                    return
                yield start + length > task.due, heavy, start
            if not heavy and every is None:
                return

    def _shift(self, piece: Piece, start: int) -> None:
        self.calendar.remove(piece)
        piece.start, piece.end = start, start + piece.length
        self.calendar.add(piece)

    def _put_at(self, piece: Piece, spot: tuple[bool, int, int]) -> None:
        """Put a part that isn't on the calendar there."""
        piece.start, piece.end = spot[2], spot[2] + piece.length
        self.calendar.add(piece)
        self._in_sequence(piece.chain)

    def _resize(self, piece: Piece, by: int) -> None:
        self.calendar.remove(piece)
        piece.end += by
        piece.rest = self.calendar.rest(piece.length)
        self.calendar.add(piece)

    def _in_sequence(self, pk: int) -> None:
        """The steps of a chain take its places in order again."""
        numbers = {step.id: number for number, step in enumerate(self.steps[pk])}
        pieces = self.laid[pk].pieces
        steps = sorted((p.step for p in pieces), key=numbers.__getitem__)
        pieces.sort(key=lambda p: p.start)
        for piece, step in zip(pieces, steps, strict=True):
            piece.step = step

    # --- the order of the chains

    def _rank(self, pk: int) -> tuple[int, int, datetime, int]:
        series = self.inputs.series[pk]
        own = self.clock.minute(series.deadline) if series.deadline is not None else NEVER
        dues = [self.due(step) for step in self.steps[pk] if step.done_at is None]
        return min([own, *dues]), -series.priority, series.created_at, pk

    def competition(self) -> list[int]:
        """Deadlines first (the earliest first), then priority, then the older chain; a chain after its own needs."""
        urgency = dict(self.rank)
        for _ in self.inputs.chains:  # what an urgent chain waits for is as urgent
            for pk, needs in self.inputs.waits.items():
                for need in needs:
                    urgency[need] = min(urgency[need], urgency[pk])
        return self.in_order(sorted(self.inputs.chains, key=lambda pk: (urgency[pk], self.rank[pk])))

    def in_order(self, wanted: list[int]) -> list[int]:
        """This order, with every chain behind the ones it waits for. Chains that wait for each other can't be: the
        first of them goes first, and that is logged."""
        order: list[int] = []
        while len(order) < len(wanted):
            left = [pk for pk in wanted if pk not in order]
            ready = [pk for pk in left if self.inputs.waits[pk] <= set(order)]
            if not ready:
                logger.warning("planner: dependency cycle involving series %s, ignoring what it waits for", left[0])
                self.inputs.waits[left[0]] = set()
            order.append((ready or left)[0])
        return order
