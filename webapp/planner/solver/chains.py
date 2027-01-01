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
   A chain that misses a deadline, or has no place, may go before chains that are more urgent, when that is no worse
   for them: they are late anyway, or have time elsewhere.
4. **Every part is looked at once more** (`polish`): it moves when there is a better place for it alone, or when a chain
   that goes after it can make way without being late or making a day heavier.
5. **What has no place gets the time that is left** (`fill`), as far as it goes; nothing moves for it.

`planner/rules` judges the plans made here and shares no code with it: `test_rules_fuzz` holds the two against each other.
"""

import logging
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import NamedTuple

from .explain import minutes_up, why_held
from .grid import NEVER, Busy, Calendar, Clock, Piece, Span, clash, on_grid
from .layout import Bounds, Days, Laid, Layout, Task
from .problem import Inputs, PartSpec, StepSpec
from .result import Event, PartPlan

logger = logging.getLogger(__name__)

ROUNDS = 6  # how often chains are served again around each other


class Worth(NamedTuple):
    """Prefer on time, then a lighter day, then an earlier start."""

    late: bool
    load: int
    start: int


class Server:
    """Serves chains on one calendar."""

    def __init__(self, inputs: Inputs, events: Sequence[Event]) -> None:
        self.inputs = inputs
        self.clock = Clock(inputs.now, inputs.hi - inputs.now, inputs.tz)
        self.now = on_grid(self.clock.minute_after(inputs.now))
        limits = inputs.limits
        self.bounds = Bounds(
            max_part=minutes_up(limits.block) if limits.block else NEVER,
            daily=minutes_up(limits.daily) if limits.daily is not None else NEVER,
            horizon=self.clock.minute(inputs.hi),
            days={
                n: minutes_up(own) if (own := limits.days[day]) is not None else NEVER
                for n, day in enumerate(self.clock.days)
                if day in limits.days
            },
        )
        self.calendar = Calendar(
            self.clock,
            limits,
            [self._busy(event) for event in events if event.end > event.start and not self._is_label_time(event)],
            self._label_times(events),
        )
        self.steps = {pk: sorted(inputs.steps[pk], key=lambda s: s.position) for pk in inputs.chains}
        self.deadlines = {s.id: self.due(s) for steps in self.steps.values() for s in steps}
        self.held = {step.id: self._held(step) for steps in self.steps.values() for step in steps}
        self.calendar.reserve(piece for pieces in self.held.values() for piece in pieces)
        self.rank = {pk: self._rank(pk) for pk in inputs.chains}
        self.order = self.competition()
        self.laid = {pk: Laid() for pk in self.order}
        self.followers: dict[int, list[int]] = defaultdict(list)
        for chain, needs in inputs.waits.items():
            for need in needs:
                self.followers[need].append(chain)
        if limits.freeze > timedelta():
            settled: set[int] = set()
            for pk in self.order:
                if inputs.waits[pk] <= settled and self._freeze(pk):
                    settled.add(pk)

    def place(self) -> None:
        """Give all work its time: see the module's docstring."""
        self.settle()
        self.polish()
        for _ in range(ROUNDS):
            if not self.fill():
                break
            self.polish()

    def _is_label_time(self, event: Event) -> bool:
        return self.inputs.series[event.series_id].is_label_time

    def _label_times(self, events: Sequence[Event]) -> dict[int, list[Span]]:
        """Label -> where it lies."""
        times: dict[int, list[Span]] = defaultdict(list)
        for event in events:
            label = self.inputs.series[event.series_id].label
            if label is not None:
                times[label.id].append((self.clock.minute_after(event.start), self.clock.minute(event.end)))
        return times

    def _busy(self, event: Event) -> Busy:
        start, end = self.clock.minute(event.start), self.clock.minute_after(event.end)
        draining = self.inputs.series[event.series_id].draining
        rest = minutes_up(self.inputs.limits.rest_for(event.end - event.start)) if draining else 0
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
                PartPlan(p.start, p.end, p.done_at is not None, p.id, p.pinned, self._why_held(p))
                for p in own
                if p.done_at is not None or p.pinned
            ]
        return [self._hold(step, part) for part in parts]

    def _why_held(self, part: PartSpec) -> str:
        return why_held(part, self.inputs.limits, self.inputs.now, self.inputs.tz)

    def _hold(self, step: StepSpec, part: PartPlan) -> Piece:
        at, drains = self.clock, self.inputs.series[step.series_id].draining
        start, end = at.minute(part.start), at.minute_after(part.end)
        rest = self.calendar.rest(end - start) if drains else 0
        return Piece(step.series_id, step.id, start, end, drains, rest, part)

    def _freeze(self, pk: int) -> bool:
        """With a freeze horizon, parts that are about to begin keep their time too: in order, as long as all work
        before them is settled, and only where they could be placed today. Return whether the whole chain is settled."""
        limits, now = self.inputs.limits, self.inputs.now
        gaps = self.calendar.gaps(self.inputs.series[pk])
        follows = 0
        for task in self.tasks(pk, since=0):
            left = task.left
            follows = max(follows, task.begins)
            held = self.held[task.step.id]
            fixed = len(held)
            begins = max(self.now, follows)
            for part in self.inputs.parts.get(task.step.id, []):
                if part.done_at is not None or part.pinned:
                    continue
                piece = self._hold(task.step, PartPlan(part.start, part.end, pk=part.id, why=self._why_held(part)))
                near = part.end > now and part.start < now + limits.freeze and not part.no_room
                if not near or piece.start < follows or piece.end > min(task.ends, task.due):
                    break
                day = self.clock.day(piece.start)
                capacity = self.bounds.capacity(day, piece.draining, self.calendar.load.get(day, 0))
                if not self.bounds.shortest(left, task.smallest) <= piece.length <= min(capacity, left):
                    break
                if self.bounds.cut(left, piece.length, task.smallest) != piece.length:
                    break
                gap = next((gap for gap in gaps if gap.start <= piece.start and piece.end <= gap.end), None)
                fits = gap and self.calendar.fit(gap, piece.draining, piece.start, piece.length, piece.length)
                if not fits or fits[0] != piece.start:
                    break
                held.append(piece)
                self.calendar.add(piece)
                left, follows = left - piece.length, piece.end
            if left:
                if len(held) > fixed:
                    self._check_frozen_split(replace(task, begins=begins), left, fixed)
                return False
        return True

    def _check_frozen_split(self, task: Task, left: int, fixed: int) -> None:
        """Release tentative freezes only when doing so lets the whole step fit. Ignore preferences for light
        days in both trials. The first `fixed` pieces are pins and completed work, which stay on the calendar."""
        pk = task.step.series_id
        if not self._lay_out(pk, [replace(task, left=left)], {}, task.number, {task.number: {}}).missing:
            return
        held = self.held[task.step.id]
        frozen = held[fixed:]
        del held[fixed:]
        for piece in frozen:
            self.calendar.remove(piece)
        if self._lay_out(pk, [task], {}, task.number, {task.number: {}}).missing:
            held.extend(frozen)
            for piece in frozen:
                self.calendar.add(piece)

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
        waiting = [p.start for chain in self.followers[pk] for p in self._placed(chain) if self._still_counts(p)]
        # A pin bounds every step before its own. Find those bounds in one backwards pass.
        until = min([self.bounds.horizon, *waiting])
        ends = {}
        for step in reversed(self.steps[pk]):
            ends[step.id] = until
            until = min([until, *(p.start for p in self.held[step.id] if self._still_counts(p))])
        found = []
        for number, step in enumerate(self.steps[pk]):
            held = self.held[step.id]
            left = max(0, step.duration_minutes - sum(piece.length for piece in held))
            if step.done_at is None and left:
                shortest = (
                    min(step.min_part_minutes, self.bounds.max_part) if step.splittable else step.duration_minutes
                )
                own = max(self._minute(step.not_before), self._minute(step.pinned_not_before))
                start = max(begins, own)
                found.append(
                    Task(step, number, left, min(shortest, left), start, ends[step.id], self.deadlines[step.id])
                )
            begins = max([begins, *(piece.end for piece in held)])
        return found

    def _placed(self, pk: int) -> list[Piece]:
        held = [*self.held[step.id] for step in self.steps[pk]]
        return held + self.laid[pk].pieces

    def end_of(self, pk: int) -> int:
        return max([self.laid[pk].full, *(piece.end for piece in self._placed(pk))])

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
                free[day] = min(time, max(0, self.bounds.energy(day) - self.calendar.load.get(day, 0) + mine[day]))
        return todo, sum(free.values())

    # --- placing it

    def serve(self, pk: int) -> Laid:
        """The lightest days that still meet the deadlines: see the module's docstring."""
        tasks = self.tasks(pk)
        if any(self.laid[need].unplaced for need in self.inputs.waits[pk]):
            return Laid(unplaced={step.id for step in self.steps[pk] if step.done_at is None})
        allowed: dict[int, int] = {}  # day -> how tiring it may be
        hopeless: set[tuple[int, int]] = set()  # what heavier days don't help
        recut: dict[int, Days] = {}  # the steps that only get done (in time) when they are cut in another way
        hurry = -1  # the steps up to this number can't all be on time: no more light days for them
        laid = self._lay_out(pk, tasks, allowed, hurry, recut)
        while missed := sorted(miss for miss in laid.missed if miss not in hopeless):
            until, number = missed[0]
            helped = self._heavier(pk, tasks, allowed, laid, until, number, hurry, recut)
            if helped is None and number not in recut:
                recut[number] = {}
                laid = self._lay_out(pk, tasks, allowed, hurry, recut)
            elif helped is None:
                hopeless.add(missed[0])
                late = self._late_steps(laid)
                if number > hurry and any(task.number == number and task.step.id in late for task in tasks):
                    hurry = number
                    laid = self._lay_out(pk, tasks, allowed, hurry, recut)
            else:
                allowed, laid = helped
        for day in sorted(allowed, key=lambda day: -allowed[day]):  # a day that needn't be heavier after all
            lighter = {other: load for other, load in allowed.items() if other != day}
            without = self._lay_out(pk, tasks, lighter, hurry, recut)
            if without.score <= laid.score:
                allowed, laid = lighter, without
        return laid

    def _heavier(
        self,
        pk: int,
        tasks: list[Task],
        allowed: dict[int, int],
        laid: Laid,
        until: int,
        number: int,
        hurry: int,
        recut: Mapping[int, Days],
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
            laid = self._lay_out(pk, tasks, allowed, hurry, recut)
        return allowed, laid

    def _late_steps(self, laid: Laid) -> set[int]:
        return {p.step for p in laid.pieces if p.end > self.deadlines[p.step]}

    def hurries(self, piece: Piece, tasks: dict[int, Task]) -> bool:
        """Its step is late, or a later one."""
        number = tasks[piece.step].number
        return any(tasks[step].number >= number for step in self._late_steps(self.laid[piece.chain]))

    def _lay_out(
        self, pk: int, tasks: list[Task], allowed: dict[int, int], hurry: int, recut: Mapping[int, Days]
    ) -> Laid:
        """All work of a chain in order, each piece at the first time it may have."""
        series = self.inputs.series[pk]
        held = [*self.held[step.id] for step in self.steps[pk]]
        light_days = series.draining or self.is_spread(pk)
        layout = Layout(
            self.calendar,
            self.bounds,
            series,
            light_days=light_days,
            held=held,
            allowed=allowed,
            hurry=hurry,
            recut=recut,
        )
        return layout.lay_out(tasks)

    def put(self, pk: int, laid: Laid) -> None:
        """Make this how the chain is laid out."""
        for piece in self.laid[pk].pieces:
            self.calendar.remove(piece)
        self.laid[pk] = laid
        for piece in laid.pieces:
            self.calendar.add(piece)

    def settle(self) -> None:
        """Serve all chains, and again around each other until nothing changes."""
        for pk in self.order:
            self.put(pk, Laid())
        for pk in self.order:
            self.put(pk, self.serve(pk))
        for _ in range(ROUNDS):
            changed = False
            for pk in self.order:
                before = self.laid[pk]
                self.put(pk, Laid())
                after = self.serve(pk)
                same = [(p.start, p.end) for p in after.pieces] == [(p.start, p.end) for p in before.pieces]
                better = after.score <= before.score and not same
                self.put(pk, after if better else before)
                changed |= better
            if not changed:
                break
        for pk in self.order:
            if self._late_steps(self.laid[pk]) or self.laid[pk].unplaced:
                self._go_first(pk)

    def _go_first(self, pk: int) -> None:
        """Serve a chain before more urgent ones, if that helps it and is no worse for them: first before those that are
        late anyway, then before those that are on time and may have time elsewhere."""
        waits = self.inputs.waits
        others = [
            other
            for other in self.order[: self.order.index(pk)]
            if self.laid[other].pieces and other not in waits[pk] and pk not in waits[other]
        ]
        late = [other for other in others if self._late_steps(self.laid[other])]
        tries = [late, *([other] for other in late), *([other] for other in others if other not in late), others]
        for aside in {tuple(each): each for each in tries if each}.values():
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

    def fill(self) -> bool:
        """Work without a place takes time that came free after its chain was served, behind what the chain has. Return
        whether any did."""
        filled = False
        for pk in self.order:
            laid = self.laid[pk]
            if not laid.unplaced and not laid.squeezed:
                continue
            held = {step.id: self.held[step.id] for step in self.steps[pk]}
            for step, fixed in held.items():
                self.held[step] = [*fixed, *(piece for piece in laid.pieces if piece.step == step)]
            more = self.serve(pk)  # what is placed already counts as fixed
            self.held.update(held)
            if more.pieces:
                pieces = [*laid.pieces, *more.pieces]
                self.put(pk, replace(more, pieces=pieces, late=laid.late + more.late))
                filled = True
        return filled

    # --- one part at a time

    def is_spread(self, pk: int) -> bool:
        series = self.inputs.series[pk]
        return series.spread and series.deadline is not None

    def polish(self) -> None:
        """Give single parts a better place, until none has one: see `_improve`."""
        for _ in range(ROUNDS):
            moved = False
            for pk in self.order:
                if not self.inputs.series[pk].draining and self.is_spread(pk):
                    continue  # its days are light because you asked for it, not because it is tiring
                tasks = {task.step.id: task for task in self.tasks(pk)}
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
        free = min(self._spots(piece, tasks, piece.length, hurries, now), default=None)
        if free is not None:
            self._put_at(piece, free)
            return True
        self.calendar.add(piece)
        smallest = tasks[piece.step].smallest
        if piece.draining and piece.length >= 2 * smallest and now.load:
            self._resize(piece, -smallest)
            lighter = min(self._spots(piece, tasks, smallest, hurries, now._replace(start=0)), default=None)
            if lighter is not None:
                start = lighter.start
                crumb = replace(piece, start=start, end=start + smallest, rest=self.calendar.rest(smallest))
                self.laid[piece.chain].pieces.append(crumb)
                self.calendar.add(crumb)
                self._in_sequence(piece.chain)
                return True
            self._resize(piece, smallest)
        return self._take(piece, tasks, now, hurries)

    def _take(self, piece: Piece, tasks: dict[int, Task], now: Worth, hurries: bool) -> bool:
        """Take time from other chains, if what is there has another place just as good: from those that go after this
        one, and to be on time also from work that goes first (it has to stay on time, unless it is late anyway)."""
        behind, first = [], []
        for pk, laid in self.laid.items():
            if pk == piece.chain or pk in self.inputs.waits[piece.chain]:
                continue
            if self.rank[pk] > self.rank[piece.chain]:
                behind += laid.pieces
            elif now.late:
                first += laid.pieces
        if first and self._take_from([*behind, *first], piece, tasks, Worth(False, NEVER, 0), hurries):
            return True
        return bool(behind) and self._take_from(behind, piece, tasks, now, hurries)

    def _take_from(self, behind: list[Piece], piece: Piece, tasks: dict[int, Task], now: Worth, hurries: bool) -> bool:
        """Take a place that is better than `now` from these parts."""
        for each in [piece, *behind]:
            self.calendar.remove(each)
        wanted = sorted(self._spots(piece, tasks, piece.length, hurries, now, every=behind))
        for each in [piece, *behind]:
            self.calendar.add(each)
        loads = dict(self.calendar.load)
        for spot in wanted:
            moved = [(piece, piece.start)]
            self._shift(piece, spot.start)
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

    def _is_better(self, piece: Piece, tasks: dict[int, Task], now: Worth, hurries: bool) -> bool:
        day = self.clock.day(piece.start)
        tired = piece.draining and self.calendar.load[day] > self.bounds.energy(day)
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
        spots = self._spots(piece, tasks, piece.length, hurries, Worth(late, NEVER, 0), every=[])
        places = [
            s for s in spots if s.load <= loads.get(self.clock.day(s.start), 0) and self.clock.day(s.start) != leave
        ]
        self.calendar.add(piece)
        if places:
            moved.append((piece, piece.start))
            self._shift(piece, min(places).start)
        return bool(places)

    def _heavy(self, start: int, task: Task, length: int) -> int:
        """How tiring the day is with this much more on it; a day with one smallest piece never is."""
        load = self.calendar.load.get(self.clock.day(start), 0) + length
        return load if load > task.smallest else 0

    def _worth(self, piece: Piece, tasks: dict[int, Task], hurries: bool) -> Worth:
        """(Late, how tiring its day is unless it hurries, when it starts): smaller is better."""
        task = tasks[piece.step]
        heavy = self._heavy(piece.start, task, 0) if piece.draining and not hurries else 0
        return Worth(piece.end > task.due, heavy, piece.start)

    def _spots(
        self,
        piece: Piece,
        tasks: dict[int, Task],
        length: int,
        hurries: bool,
        beat: Worth,
        every: list[Piece] | None = None,
    ) -> Iterator[Worth]:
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
        until = task.ends if beat.late else min(task.ends, task.due)
        # A day with zero weight cannot be improved on. Only an earlier start can win.
        if not beat.load:
            until = min(until, beat.start + length - 1)
        for p in later:
            if p.length != length:
                until = min(until, p.start)
                break
        gaps = self.calendar.gaps(self.inputs.series[piece.chain])
        for gap in gaps[bisect_right(gaps, begins, key=lambda gap: gap.end) :]:
            if gap.start >= until:
                return
            load = self.calendar.load.get(gap.day, 0)
            if length > self.bounds.capacity(gap.day, piece.draining, load):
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
                worth = Worth(start + length > task.due, heavy, start)
                if worth < beat:
                    yield worth
            if not heavy and every is None:
                return

    def _shift(self, piece: Piece, start: int) -> None:
        self.calendar.remove(piece)
        piece.start, piece.end = start, start + piece.length
        self.calendar.add(piece)

    def _put_at(self, piece: Piece, spot: Worth) -> None:
        """Put a part that isn't on the calendar there."""
        piece.start, piece.end = spot.start, spot.start + piece.length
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
        dues = [self.deadlines[step.id] for step in self.steps[pk] if step.done_at is None]
        return min([own, *dues]), -series.priority, series.created_at, pk

    def competition(self) -> list[int]:
        """Deadlines first (the earliest first), then priority, then the older chain; a chain after its own needs."""
        urgency = dict(self.rank)
        for _ in self.inputs.chains:  # what an urgent chain waits for is as urgent
            changed = False
            for pk, needs in self.inputs.waits.items():
                for need in needs:
                    if urgency[need] > urgency[pk]:
                        urgency[need] = urgency[pk]
                        changed = True
            if not changed:
                break
        return self.in_order(sorted(self.inputs.chains, key=lambda pk: (urgency[pk], self.rank[pk])))

    def in_order(self, wanted: list[int]) -> list[int]:
        """This order, with every chain behind the ones it waits for. Chains that wait for each other can't be: the
        first of them goes first, and that is logged."""
        order: list[int] = []
        done: set[int] = set()
        while wanted:
            ready = next((pk for pk in wanted if self.inputs.waits[pk] <= done), None)
            if ready is None:
                ready = wanted[0]
                logger.warning("planner: dependency cycle involving series %s, ignoring what it waits for", ready)
                self.inputs.waits[ready] = set()
            wanted.remove(ready)
            order.append(ready)
            done.add(ready)
        return order
