"""What the rules talk about: your calendar and the plan made for it, as things with names.

Everything here is something you entered or can see on the calendar. How the solver got there (its queue, its searches,
its reasons) has no name, so no rule can depend on it.

What you didn't set limits nothing: a missing deadline is `FOREVER`, a missing minimum start `LONG_AGO` and a missing
limit `ENDLESS`, so the rules compare times without asking whether they are there.
"""

import calendar
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator, Sequence
from copy import copy
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from functools import cached_property
from itertools import tee
from typing import Any

from planner.solver import Event, OccurrenceChange, PartPlan, PartSpec, Plan, Problem, SeriesSpec, StepSpec, clock
from planner.solver import Label as MadeLabel
from planner.solver.pipeline import prepare
from planner.solver.recurrence import Slot, is_moved, slots
from planner.solver.timeline import at_local, local_day

FOREVER = datetime(9000, 1, 1, tzinfo=UTC)
LONG_AGO = datetime(1900, 1, 1, tzinfo=UTC)
ENDLESS = timedelta(days=9999)
NEARBY = timedelta(days=1)
EVERY_DAY = "0123456"
type Asked = tuple[str, MadeLabel | None]  # what a chain may use: days, label


def _utc(moment: datetime) -> datetime:
    return moment if moment.year == 1 else moment.astimezone(UTC)  # (year 1 has no earlier day to convert to)


@dataclass(eq=False)
class Label:
    """A name for time, like "Work" or "default", with the intervals that carry it."""

    name: str
    draining: bool = False
    intervals: list[Interval] = field(default_factory=list, repr=False)  # in order

    @cached_property
    def _starts(self) -> list[datetime]:
        return [interval.start for interval in self.intervals]

    def holding(self, moment: datetime) -> Interval | None:
        """The interval `moment` is in. (For labels whose intervals don't overlap: those of chains.)"""
        index = bisect_right(self._starts, moment) - 1
        return self.intervals[index] if index >= 0 and moment < self.intervals[index].end else None

    def __str__(self) -> str:
        return self.name or "a label without a name"


@dataclass(eq=False)
class Chain:
    world: World = field(repr=False)
    spec: SeriesSpec = field(repr=False)
    steps: list[Step] = field(default_factory=list, repr=False)
    parts: list[Part] = field(default_factory=list, repr=False)  # in the order of the work
    waits_for: list[Chain] = field(default_factory=list, repr=False)  # it dependsOn these...
    needs: list[Chain] = field(default_factory=list, repr=False)  # ...and, through them, on these
    waited_by: list[Chain] = field(default_factory=list, repr=False)  # these depend on it

    def __post_init__(self) -> None:
        self.priority = self.spec.priority
        self.created = _utc(self.spec.created_at)
        self.draining = self.spec.draining
        self.min_start = _utc(self.spec.not_before or LONG_AGO)
        self.deadline = _utc(self.spec.deadline or FOREVER)

    @cached_property
    def label(self) -> Label:
        """Whose intervals it may use."""
        return self.world.label_for(self)

    @cached_property
    def start(self) -> datetime:
        return min((part.start for part in self.parts if not part.no_place), default=FOREVER)

    @cached_property
    def next_start(self) -> datetime:
        """Only work still ahead can bound a prerequisite. Completed history stays where it was."""
        return min((p.start for p in self.parts if p.planned or p.fixed), default=FOREVER)

    @cached_property
    def end(self) -> datetime:
        placed = (part for step in self.steps if not step.no_place for part in step.parts if not part.no_place)
        return max((part.end for part in placed), default=LONG_AGO)

    def __str__(self) -> str:
        return self.spec.title or f"chain {self.spec.id}"


@dataclass(eq=False)
class Step:
    chain: Chain = field(repr=False)
    spec: StepSpec = field(repr=False)
    late: bool  # marked late
    no_place: bool  # marked as having no place
    parts: list[Part] = field(default_factory=list, repr=False)
    earlier: list[Step] = field(default_factory=list, repr=False)  # Step(1) to Step(N-1)

    def __post_init__(self) -> None:
        spec = self.spec
        self.position = spec.position
        self.length = spec.length
        self.done = spec.done_at is not None
        self.deadline = _utc(spec.deadline or FOREVER)
        self.min_start = max(_utc(spec.not_before or LONG_AGO), _utc(spec.pinned_not_before or LONG_AGO))
        shortest = min(timedelta(minutes=spec.min_part_minutes), self.chain.world.limits.max_part)
        self.min_part = shortest if spec.splittable else self.length  # all of it, if you don't allow it to be split

    @cached_property
    def left(self) -> timedelta:
        """What is neither finished nor placed by hand: the planner's to place."""
        held = sum((part.length for part in self.parts if part.done or part.by_hand), timedelta())
        return timedelta() if self.done else max(timedelta(), self.length - held)

    def __str__(self) -> str:
        return f"{self.chain}, step {self.position}"


@dataclass(eq=False)
class Block:
    """Time that is taken: a part, or an interval."""

    world: World = field(repr=False)
    start: datetime
    end: datetime

    @property
    def draining(self) -> bool:
        raise NotImplementedError

    @property
    def length(self) -> timedelta:
        return self.end - self.start

    @property
    def day(self) -> date:
        return self.world.day(self.start)

    def overlaps(self, other: Block) -> bool:
        return self.start < other.end and other.start < self.end

    def when(self) -> str:
        return f"{self.world.say(self.start)}-{self.end.astimezone(self.world.tz):%H:%M}"


@dataclass(eq=False)
class Interval(Block):
    """A stretch of labelled time: an event, the default time between events, or time you gave a label (`covers`), which
    lies over the others and isn't taken."""

    label: Label
    drains: bool = False
    asked_start: datetime | None = None  # where you put it; default time is what is left
    asked_length: timedelta | None = None
    covers: bool = False  # it only says where the chains of its label may go
    dropped: bool = False  # you put it there, and the plan leaves it out
    taken_until: datetime = LONG_AGO  # when everything that began before it has ended

    @property
    def draining(self) -> bool:
        return self.drains

    def __str__(self) -> str:
        return f"{self.label}, {self.when()}"


@dataclass(eq=False)
class Part(Block):
    chain: Chain = field(repr=False)
    step: Step = field(repr=False)
    done: bool = False
    by_hand: bool = False  # you placed it
    no_place: bool = False  # it doesn't fit before something placed by hand
    late: bool = False  # marked late
    shown: bool = True  # it is on the calendar, as one block
    before: int = 0  # how many parts of the chain are in front of it...
    behind: int = 0  # ...and where the ones behind it begin
    tried_for: Part | None = field(default=None, repr=False)  # a place that is tried: the part it is tried for...
    gone: frozenset[Part] = frozenset()  # ...and the parts that make way for it

    @property
    def planned(self) -> bool:
        """The planner chose this time: you didn't, and the work isn't finished."""
        return not self.by_hand and not self.done and not self.no_place

    @property
    def fixed(self) -> bool:
        """A pin, or recorded work still taking time. Finished history places no limit on new work."""
        return self.end > self.world.now if self.done else self.by_hand

    @property
    def draining(self) -> bool:
        return self.chain.draining

    @property
    def earlier(self) -> list[Part]:
        """The parts of its chain in front of it."""
        return self.chain.parts[: self.before]

    @property
    def later(self) -> list[Part]:
        return self.chain.parts[self.behind :]

    @property
    def around(self) -> list[Block]:
        """What takes time within a day of it: the other parts, and labelled time that isn't free."""
        return [
            block
            for block in self.world.around(self.start - NEARBY, self.end + NEARBY)
            if block is not self and block is not self.tried_for and block not in self.gone
        ]

    @property
    def others(self) -> list[Part]:
        """Every other part within a day of it, of any chain."""
        return [block for block in self.around if isinstance(block, Part)]

    @property
    def interval(self) -> Interval | None:
        """The one it starts in."""
        return self.world.interval_at(self.start, self.chain)

    def __str__(self) -> str:
        parts = self.step.parts
        number = f" ({parts.index(self) + 1}/{len(parts)})" if len(parts) > 1 and self in parts else ""
        return f"{self.step}{number}, {self.when()}{' (no place)' if self.no_place else ''}"


@dataclass(eq=False)
class Stored:
    """A part as it was before this plan was made."""

    step: Step
    spec: PartSpec
    part: Part | None  # what became of it

    def __post_init__(self) -> None:
        self.start = _utc(self.spec.start)
        self.length = self.spec.length
        self.done = self.spec.done_at is not None
        self.by_hand = self.spec.pinned

    def __str__(self) -> str:
        return f"{self.step}, stored at {self.step.chain.world.say(self.start)}"


@dataclass(frozen=True)
class Limits:
    max_part: timedelta  # max_part_size
    daily: timedelta  # the energy of a day
    days: dict[date, timedelta] = field(default_factory=dict, hash=False)  # days given an energy of their own

    def energy(self, day: date) -> timedelta:
        """The energy of one (local) day."""
        return self.days.get(day, self.daily)


class World:
    """Everything the rules can mention about one plan."""

    def __init__(self, problem: Problem, plan: Plan) -> None:
        self.problem, self._plan = problem, plan
        self._remembered: dict[object, Iterator[Any]] = {}
        self.tz = problem.tz
        self.now = _utc(problem.now)
        self.horizon = self.now + problem.horizon
        self.limits = Limits(
            problem.limits.block or ENDLESS,
            problem.limits.daily if problem.limits.daily is not None else ENDLESS,
            {day: value if value is not None else ENDLESS for day, value in problem.limits.days.items()},
        )
        self.chains = self._read_chains()
        self._read_steps()
        self.steps = [*chain.steps for chain in self.chains]
        self.parts = [*chain.parts for chain in self.chains]
        self.stored = [*self._read_stored(step) for step in self.steps]
        self._labels: dict[str, Label] = {}  # events with one title share a label
        self._made_labels: dict[int, Label] = {}  # those you made, by their id
        self._own_labels: dict[Asked, Label] = {}
        found = self._read_events()
        self.events = [interval for interval in found if not interval.covers]
        self.label_times = [interval for interval in found if interval.covers]
        taking_time: list[Block] = [event for event in self.events if not event.dropped]
        taking_time += [part for part in self.parts if not part.no_place]
        self._blocks = sorted(taking_time, key=lambda block: block.start)
        self._starts = [block.start for block in self._blocks]
        self._longest = max((block.length for block in self._blocks), default=timedelta())

    def remember[T](self, key: object, things: Callable[[], Iterator[T]]) -> Iterator[T]:
        """The same things as the last time with this key, and only worked out as far as anybody asked for them."""
        if key not in self._remembered:
            self._remembered[key] = things()
        self._remembered[key], again = tee(self._remembered[key])
        return again

    def all(self, kind: type) -> Sequence[object]:
        """Every thing of one kind."""
        things: dict[type, Sequence[object]] = {
            Chain: self.chains,
            Step: self.steps,
            Part: self.parts,
            Stored: self.stored,
        }
        if kind in {Interval, Label}:
            return self.intervals if kind is Interval else self.labels
        return things[kind]

    def around(self, start: datetime, end: datetime) -> list[Block]:
        """The events and parts that share time with [start, end)."""
        first = bisect_left(self._starts, start - self._longest)
        return [block for block in self._blocks[first : bisect_left(self._starts, end)] if block.end > start]

    def trial(self, thing: Part | Step) -> Part:
        """A part to try other times with: this one, or the work a step still needs after the parts it keeps."""
        if isinstance(thing, Part):
            part = copy(thing)
            part.tried_for = thing
        else:
            before = thing.parts[-1].behind if thing.parts else sum(len(step.parts) for step in thing.earlier)
            part = Part(self, self.now, self.now, thing.chain, thing, before=before, behind=before)
        part.done = part.by_hand = part.no_place = False
        return part

    # --- labelled time: every moment is default time, and the labels you made lie over it

    @cached_property
    def default(self) -> Label:
        """All time that no event takes."""
        taken = [event for event in self.events if not event.dropped]
        begin = self.at(self.day(min([self.now, *(event.start for event in taken)])), time.min)
        end = self.at(self.day(self.horizon) + timedelta(days=1), time.min)
        return self._free("default", begin, end)

    def _free(
        self,
        name: str,
        begin: datetime,
        end: datetime,
        days: str = EVERY_DAY,
        made: MadeLabel | None = None,
    ) -> Label:
        """What is left of each of these days where the label `made` lies. (It never runs past midnight.)"""
        label = Label(name)
        taken = [(event.start, event.end) for event in self.events if not event.dropped]
        if made is not None and made.all_time:
            taken += [span for other in made.outside for span in self._times(other)]
        elif made is not None:  # what the label doesn't cover is as good as taken
            reached = LONG_AGO
            for start, stop in self._times(made):
                if start > reached:
                    taken.append((reached, start))
                reached = max(reached, stop)
            taken.append((reached, FOREVER))
        taken.sort()
        first, day = 0, self.day(begin)
        while (opens := self.at(day, time.min)) < end:
            closes = self.at(day + timedelta(days=1), time.min)
            cursor = opens if str(day.weekday()) in days else closes
            for start, stop in taken[first:]:
                if start >= closes or cursor >= closes:
                    break
                if start > cursor:
                    label.intervals.append(Interval(self, cursor, start, label))
                cursor = max(cursor, stop)
            if cursor < closes:
                label.intervals.append(Interval(self, cursor, closes, label))
            while first < len(taken) and taken[first][1] <= closes:
                first += 1
            day += timedelta(days=1)
        return label

    def label_for(self, chain: Chain) -> Label:
        """Its label as far as no event takes that time: all of it, or what is left for a chain that may only use some
        days. Without a label of yours it is the default one."""
        spec = chain.spec
        days, made = asked = (spec.allowed_weekdays, spec.label)
        if asked == (EVERY_DAY, None):
            return self.default
        if asked not in self._own_labels:
            named = "" if days == EVERY_DAY else f" on {', '.join(calendar.day_abbr[int(day)] for day in days)}"
            free = self.default.intervals
            begin, end = (free[0].start, free[-1].end) if free else (self.now, self.now)
            name = (made.name if made is not None else "default") + named
            self._own_labels[asked] = self._free(name, begin, end, days, made)
        return self._own_labels[asked]

    def _times(self, made: MadeLabel) -> list[tuple[datetime, datetime]]:
        """The times you gave a label, in order."""
        given = self._made_labels.get(made.id)
        return sorted((i.start, i.end) for i in given.intervals if not i.dropped) if given is not None else []

    def interval_at(self, moment: datetime, chain: Chain) -> Interval | None:
        own = chain.label.holding(moment)
        if own is not None:
            return own
        for block in self.around(moment, moment + timedelta(microseconds=1)):
            if isinstance(block, Interval):
                return block
        return self.default.holding(moment)

    @cached_property
    def intervals(self) -> list[Interval]:
        """All of your time, in order."""
        every = sorted([*self.events, *self.default.intervals], key=lambda interval: interval.start)
        reached = every[0].start if every else LONG_AGO
        for interval in every:
            if not interval.dropped:
                interval.taken_until = reached
                reached = max(reached, interval.end)
        return [*every, *self.label_times]

    @cached_property
    def labels(self) -> list[Label]:
        found = {id(interval.label): interval.label for interval in self.intervals}
        return [*found.values(), *self._own_labels.values()]

    # --- local time

    def day(self, moment: datetime) -> date:
        return local_day(moment, self.tz)

    def at(self, day: date, clock: time) -> datetime:
        return at_local(day, clock, self.tz)

    def time_on(self, block: Block, day: date) -> timedelta:
        """How much of a block falls on a local day."""
        midnight, next_midnight = self.at(day, time.min), self.at(day + timedelta(days=1), time.min)
        return max(timedelta(), min(block.end, next_midnight) - max(block.start, midnight))

    def energy_used(self, day: date, extra: Part | None = None, without: frozenset[Part] = frozenset()) -> timedelta:
        """Union of draining time on one local day. A trial replaces its original part."""
        start, end = self.at(day, time.min), self.at(day + timedelta(days=1), time.min)
        blocks = self.around(start, end)
        if extra is not None:
            blocks = [b for b in blocks if b is not extra and b is not extra.tried_for]
            blocks.append(extra)
            blocks.sort(key=lambda b: b.start)
        total = timedelta()
        cursor = start
        for b in blocks:
            if b.draining and b not in without:
                total += max(timedelta(), min(end, b.end) - max(cursor, b.start))
                cursor = max(cursor, b.end)
        return total

    def say(self, moment: datetime) -> str:
        return clock(moment, self.tz)

    # --- reading the problem and the plan

    def _read_chains(self) -> list[Chain]:
        waits = prepare(self.problem).waits
        chains = {spec.id: Chain(self, spec) for spec in self.problem.series if spec.is_chain}
        for pk, chain in chains.items():
            needs, frontier = set[int](), set(waits[pk])
            while frontier:
                needs |= frontier
                frontier = {*waits[other] for other in frontier} - needs
            chain.waits_for = [chains[need] for need in sorted(waits[pk])]
            chain.needs = [chains[need] for need in sorted(needs)]
            for need in chain.waits_for:
                need.waited_by.append(chain)
        return list(chains.values())

    def _read_steps(self) -> None:
        chains = {chain.spec.id: chain for chain in self.chains}
        shown: dict[int, list[Event]] = {}
        for event in self._plan.events:
            if event.step_id is not None:
                shown.setdefault(event.step_id, []).append(event)
        for spec in sorted(self.problem.steps, key=lambda step: step.position):
            chain = chains[spec.series_id]
            placement = self._plan.placements[spec.id]
            step = Step(chain, spec, placement.late, placement.unplaceable, earlier=list(chain.steps))
            chain.steps.append(step)
            for number, planned in enumerate(placement.parts, start=1):
                part = self._part(step, planned, number, shown.get(spec.id, []))
                step.parts.append(part)
                chain.parts.append(part)

    def _part(self, step: Step, planned: PartPlan, number: int, shown: list[Event]) -> Part:
        before = len(step.chain.parts)
        return Part(
            self,
            _utc(planned.start),
            _utc(planned.end),
            step.chain,
            step,
            done=planned.done,
            by_hand=planned.pinned,
            no_place=planned.no_room,
            late=planned.late,
            shown=any(event.part == number and event.start == planned.start for event in shown),
            before=before,
            behind=before + 1,
        )

    def _read_stored(self, step: Step) -> list[Stored]:
        became = {part.pk: n for n, part in enumerate(self._plan.placements[step.spec.id].parts) if part.pk is not None}
        specs = sorted((p for p in self.problem.parts if p.step_id == step.spec.id), key=lambda part: part.index)
        return [Stored(step, spec, step.parts[became[spec.id]] if spec.id in became else None) for spec in specs]

    def _read_events(self) -> list[Interval]:
        """Every event and time of a label you asked for, and any the plan has besides."""
        changes = {(change.series_id, _utc(change.original_start)): change for change in self.problem.changes}
        shown: dict[tuple[int, datetime], list[Event]] = {}
        for event in self._plan.events:
            if event.step_id is None:
                shown.setdefault((event.series_id, _utc(event.key or event.start)), []).append(event)
        inputs = prepare(self.problem)
        found: list[Interval] = []
        for spec in self.problem.series:
            if spec.is_chain:
                continue
            for slot in slots(spec, inputs.lo, inputs.hi, self.tz, self.problem.retimes, self.problem.changes):
                where = (spec.id, _utc(slot.key))
                change = changes.get(where)
                events = shown.pop(where, [])
                found += [self._event(spec, event, slot, change) for event in events]
                if not events and (change is None or change.moved_to is not None):  # it isn't there, and not cancelled
                    found.append(self._interval(spec, where[1], where[1], dropped=True))
        specs = {spec.id: spec for spec in self.problem.series}
        for (pk, _), extra in shown.items():  # nothing you asked for: they have no asked_start
            found += [self._interval(specs[pk], event.start, event.end) for event in extra]
        found.sort(key=lambda interval: interval.start)
        for interval in found:
            interval.label.intervals.append(interval)
        return found

    def _interval(self, spec: SeriesSpec, start: datetime, end: datetime, **more: Any) -> Interval:
        covers = spec.is_label_time
        drains = spec.draining and not covers  # what takes no time doesn't tire
        return Interval(self, _utc(start), _utc(end), self._label(spec), drains, covers=covers, **more)

    def _label(self, spec: SeriesSpec) -> Label:
        if spec.is_label_time and spec.label is not None:
            return self._made_labels.setdefault(spec.label.id, Label(spec.label.name))
        return self._labels.setdefault(spec.title, Label(spec.title, spec.draining))

    def _event(self, spec: SeriesSpec, event: Event, slot: Slot, change: OccurrenceChange | None) -> Interval:
        start, length = slot.start, slot.length
        if change is not None:
            if change.moved_to is not None and is_moved(change, slot.key):
                start = change.moved_to
            if change.duration_minutes:
                length = timedelta(minutes=change.duration_minutes)
        return self._interval(spec, event.start, event.end, asked_start=_utc(start), asked_length=length)
