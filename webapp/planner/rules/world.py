"""What rules talk about: a problem and the plan made for it, as things with named facts.

`VOCABULARY` lists every kind of thing with the type of each fact, so a rulebook is checked when it is read. The
facts are read from the `Problem` (what was asked) and the `Plan` (what came out); judging them is left to the
rulebook. Two come from the solver's own code: where a series' occurrences are (`recurrence.slots`) and how series
rank (`pipeline.serving_order`). The rest of the solver is never asked whether it was right.
"""

import calendar
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import cached_property

from planner.solver import Event, Kind, OccurrenceChange, PartPlan, PartSpec, Plan, Problem, SeriesSpec, StepSpec
from planner.solver.pipeline import prepare, serving_order, solve
from planner.solver.recurrence import Slot, is_moved, slots
from planner.solver.timeline import at_local, local_day

# kind of thing -> its facts and their types; "[part]" is a list of parts
_SERIES = {
    "priority": "number",
    "standing": "number",  # its priority, or the highest among the chains that wait for it
    "created": "time",
    "rank": "number",  # its place by priority: 1 is the first
    "turn": "number",  # its place in the order series were really served in
    "draining": "flag",
    "is_chain": "flag",
    "waits_for": "[chain]",
    "needs": "[chain]",  # the chains it waits for, directly or through others
}
_BLOCK = {
    "start": "time",
    "end": "time",
    "length": "duration",
    "series": "series",
    "has_time": "flag",  # it takes its time: not overridden, not without room
    "fixed": "flag",  # held before anything is placed: finished, pinned, or moved by you
    "why": "text",
    "nearby": "[block]",  # everything within a day of it
}
VOCABULARY: dict[str, dict[str, str]] = {
    "series": _SERIES,
    "chain": {
        **_SERIES,
        "days": "weekdays",  # the weekdays it may use
        "window_start": "clock",
        "window_end": "clock",
        "not_before": "time",
        "deadline": "time",
        "spread": "flag",
        "steps": "[step]",  # in order
        "end": "time",  # of its last work
    },
    "step": {
        "chain": "chain",
        "length": "duration",
        "splittable": "flag",
        "shortest_part": "duration",
        "not_before": "time",
        "moved_to": "time",  # "not before", set by moving the step by hand
        "deadline": "time",
        "done": "flag",
        "late": "flag",
        "unplaceable": "flag",
        "start": "time",
        "parts": "[part]",
        "earlier": "[step]",  # the steps of its chain in front of it
    },
    "block": _BLOCK,
    "event": {
        **_BLOCK,
        "given_start": "time",  # where its series puts it
        "given_length": "duration",
        "moved_to": "time",  # where you put it
        "resized_to": "duration",
        "overridden": "flag",
        "reported": "duration",  # how much of it the plan says is under something of higher priority
    },
    "part": {
        **_BLOCK,
        "chain": "chain",
        "step": "step",
        "done": "flag",
        "pinned": "flag",
        "frozen": "flag",  # kept where the last plan had it, by the freeze horizon
        "no_room": "flag",
        "late": "flag",
        "shown": "flag",  # on the calendar
        "earlier": "[part]",  # the work of its chain in front of it
        "later": "[part]",  # ...and behind it
        "batch": "[part]",  # the parts of its step that were placed together, itself included
    },
    "occurrence": {
        "series": "series",
        "cancelled": "flag",
        "event": "event",
    },
    "stored": {  # a part as the last plan left it
        "start": "time",
        "end": "time",
        "length": "duration",
        "done": "flag",
        "pinned": "flag",
        "no_room": "flag",
        "step": "step",
        "part": "part",  # what became of it
        "earlier": "[stored]",  # the stored parts of its chain in front of it
    },
    "limits": {
        "block": "duration",
        "daily": "duration",
        "rest_per_hour": "duration",
        "full_block": "duration",
        "freeze": "duration",
    },
    "plan": {"unplaceable": "number", "late": "number"},  # how many steps are
}
ALSO_A = {
    "part": "block",
    "event": "block",
    "interval": "block",
    "chain": "series",
}  # a part can stand where a block is expected
GLOBALS = {"now": "time", "horizon": "time", "limits": "limits", "plan": "plan", "by_priority": "plan"}


@dataclass(frozen=True)
class Words:
    """What a rulebook can mention: kinds of things with their facts, and what is known everywhere."""

    things: dict[str, dict[str, str]]
    globals: dict[str, str]


WORDS = Words(VOCABULARY, GLOBALS)
NEARBY = timedelta(days=1)


FREE = SeriesSpec(0, "free time", Kind.SINGLE)


def utc(moment: datetime | None) -> datetime | None:
    return None if moment is None else _sure(moment)


def _sure(moment: datetime) -> datetime:
    return moment if moment.year == 1 else moment.astimezone(UTC)  # (year 1 has no earlier day to convert to)


@dataclass(eq=False)
class Series:
    world: World = field(repr=False)
    spec: SeriesSpec
    rank: int
    turn: int
    waits_for: list[Chain] = field(default_factory=list, repr=False)
    needs: list[Chain] = field(default_factory=list, repr=False)
    standing: int = 0

    def __post_init__(self) -> None:
        self.priority = self.spec.priority
        self.created = _sure(self.spec.created_at)
        self.draining = self.spec.draining
        self.is_chain = self.spec.is_chain

    def __str__(self) -> str:
        return self.spec.title or f"series {self.spec.id}"


@dataclass(eq=False)
class Label:
    """A name for time, like "Work" or "free time", with the intervals that carry it."""

    name: str
    draining: bool = False
    intervals: list[Interval] = field(default_factory=list, repr=False)  # in order

    @cached_property
    def _starts(self) -> list[datetime]:
        return [interval.start for interval in self.intervals]

    def holding(self, moment: datetime) -> Interval | None:
        """The interval `moment` is in. (For labels whose intervals don't overlap: free time.)"""
        index = bisect_right(self._starts, moment) - 1
        return self.intervals[index] if index >= 0 and moment < self.intervals[index].end else None

    def __str__(self) -> str:
        return self.name or "a label without a name"


@dataclass(eq=False)
class Chain(Series):
    steps: list[Step] = field(default_factory=list, repr=False)
    parts: list[Part] = field(default_factory=list, repr=False)  # in the order of the work
    waited_by: list[Chain] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.days = self.spec.allowed_weekdays
        self.window_start: time | None = self.spec.window_start
        self.window_end: time | None = self.spec.window_end
        self.not_before = utc(self.spec.not_before)
        self.deadline = utc(self.spec.deadline)
        self.spread = self.spec.spread
        self.min_start = self.not_before

    @cached_property
    def label(self) -> Label:
        return self.world.label_for(self)

    @cached_property
    def start(self) -> datetime | None:
        return min((part.start for part in self.parts if part.has_time), default=None)

    @cached_property
    def end(self) -> datetime | None:
        return max(
            (p.end for step in self.steps if not step.unplaceable for p in step.parts if p.has_time), default=None
        )


@dataclass(eq=False)
class Step:
    chain: Chain = field(repr=False)
    spec: StepSpec
    late: bool
    unplaceable: bool
    parts: list[Part] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        self.length = self.spec.length
        self.splittable = self.spec.splittable
        self.shortest_part = timedelta(minutes=self.spec.min_part_minutes)
        self.not_before = utc(self.spec.not_before)
        self.moved_to = utc(self.spec.pinned_not_before)
        self.deadline = utc(self.spec.deadline)
        self.done = self.spec.done_at is not None
        self.position = self.spec.position
        self.no_place = self.unplaceable
        self.min_start = max((m for m in (self.not_before, self.moved_to) if m is not None), default=None)
        limit = self.chain.world.limits.block or self.shortest_part
        self.min_part = min(self.shortest_part, limit) if self.splittable else self.length

    @cached_property
    def left(self) -> timedelta:
        """What is neither finished nor placed by hand."""
        held = sum((part.length for part in self.parts if part.fixed), timedelta())
        return timedelta() if self.done else max(timedelta(), self.length - held)

    @cached_property
    def start(self) -> datetime | None:
        return min((part.start for part in self.parts if part.has_time), default=None)

    @cached_property
    def earlier(self) -> list[Step]:
        return self.chain.steps[: self.chain.steps.index(self)]

    def __str__(self) -> str:
        return f"{self.chain}, step {self.spec.position}"


@dataclass(eq=False)
class Block:
    world: World = field(repr=False)
    series: Series
    start: datetime
    end: datetime
    why: str = ""

    @property
    def has_time(self) -> bool:
        return True

    @property
    def fixed(self) -> bool:
        return False

    @property
    def length(self) -> timedelta:
        return self.end - self.start

    @property
    def draining(self) -> bool:
        return self.series.draining

    @property
    def nearby(self) -> list[Block]:
        return [block for block in self.world.around(self.start - NEARBY, self.end + NEARBY) if block is not self]

    def overlaps(self, other: Block) -> bool:
        return self.start < other.end and other.start < self.end

    def when(self) -> str:
        return f"{self.world.say(self.start)}-{self.end.astimezone(self.world.tz):%H:%M}"


@dataclass(eq=False)
class CalendarEvent(Block):
    given_start: datetime | None = None
    given_length: timedelta | None = None
    moved_to: datetime | None = None
    resized_to: timedelta | None = None
    overridden: bool = False
    reported: timedelta = timedelta()

    @property
    def has_time(self) -> bool:
        return not self.overridden

    @property
    def fixed(self) -> bool:
        return self.moved_to is not None

    def __str__(self) -> str:
        return f"{self.series}, {self.when()}"


@dataclass(eq=False)
class Interval(Block):
    """A stretch of labelled time: what you set (an event), or the free time between."""

    label: Label = field(kw_only=True)
    asked_start: datetime | None = None  # where you put it; free time is what is left
    asked_length: timedelta | None = None
    dropped: bool = False  # you put it there, and the plan leaves it out
    taken_until: datetime | None = None  # when everything that began before it has ended

    @property
    def has_time(self) -> bool:
        return not self.dropped

    def __str__(self) -> str:
        return f"{self.label}, {self.when()}"


@dataclass(eq=False)
class Part(Block):
    chain: Chain = field(kw_only=True, repr=False)
    step: Step = field(kw_only=True, repr=False)
    done: bool = False
    pinned: bool = False
    frozen: bool = False
    no_room: bool = False
    late: bool = False
    shown: bool = True
    before: int = 0  # how many parts of the chain are in front of it...
    behind: int = 0  # ...and where the ones behind it begin
    batch: list[Part] = field(default_factory=list, repr=False)
    origin: Part | None = field(default=None, repr=False)  # a place that is tried: the part it is tried for...
    gone: frozenset[int] = frozenset()  # ...and the parts that make way for it

    @property
    def has_time(self) -> bool:
        return not self.no_room

    @property
    def no_place(self) -> bool:
        return self.no_room

    @property
    def by_hand(self) -> bool:
        return self.pinned

    @property
    def around(self) -> list[Block]:
        """What takes time within a day of it: the other parts, and labelled time that isn't free."""
        return [
            block
            for block in self.world.around(self.start - NEARBY, self.end + NEARBY)
            if block.has_time and block is not self and block is not self.origin and id(block) not in self.gone
        ]

    @property
    def others(self) -> list[Part]:
        return [block for block in self.around if isinstance(block, Part)]

    @property
    def interval(self) -> Interval | None:
        return self.world.interval_at(self.start, self.chain)

    @property
    def fixed(self) -> bool:
        return self.done or self.pinned

    @property
    def earlier(self) -> list[Part]:
        return self.chain.parts[: self.before]

    @property
    def later(self) -> list[Part]:
        return self.chain.parts[self.behind :]

    def __str__(self) -> str:
        parts = self.step.parts
        number = f" ({parts.index(self) + 1}/{len(parts)})" if len(parts) > 1 and self in parts else ""
        return f"{self.step}{number}, {self.when()}{' (no room)' if self.no_room else ''}"


@dataclass(eq=False)
class Occurrence:
    series: Series
    key: datetime
    cancelled: bool
    event: CalendarEvent | None

    def __str__(self) -> str:
        return f"{self.series} of {self.series.world.say(self.key)}"


@dataclass(eq=False)
class Stored:
    step: Step
    spec: PartSpec
    part: Part | None
    siblings: list[Stored] = field(default_factory=list, repr=False)  # the chain's stored parts, in order

    def __post_init__(self) -> None:
        self.start = _sure(self.spec.start)
        self.end = _sure(self.spec.end)
        self.length = self.spec.length
        self.done = self.spec.done_at is not None
        self.pinned = self.by_hand = self.spec.pinned
        self.no_room = self.spec.no_room

    @cached_property
    def earlier(self) -> list[Stored]:
        return self.siblings[: self.siblings.index(self)]

    def __str__(self) -> str:
        return f"{self.step}, stored at {self.step.chain.world.say(self.start)}"


@dataclass(frozen=True)
class LimitFacts:
    block: timedelta | None
    daily: timedelta | None
    rest_per_hour: timedelta
    full_block: timedelta
    freeze: timedelta

    @property
    def max_part(self) -> timedelta | None:
        return self.block

    @property
    def energy(self) -> timedelta | None:
        return self.daily

    def __str__(self) -> str:
        return "the limits"


@dataclass(frozen=True)
class PlanFacts:
    unplaceable: int
    late: int

    def __str__(self) -> str:
        return "the plan"


class World:
    """Everything the rules can mention about one plan."""

    def __init__(self, problem: Problem, plan: Plan) -> None:
        self.problem, self.solved = problem, plan
        self.found: str | None = None  # the last place that was found, for a breach to say
        self._own_labels: dict[tuple[str, time | None, time | None], Label] = {}
        self.tz = problem.tz
        self.now = _sure(problem.now)
        self.horizon = self.now + problem.horizon
        limits = problem.limits
        self.limits = LimitFacts(
            limits.block, limits.daily, timedelta(minutes=limits.rest_per_hour), limits.full_block, limits.freeze
        )
        self.plan = PlanFacts(len(plan.unplaceable), len(plan.late))
        self.series = self._read_series()
        self.chains = [series for series in self.series if isinstance(series, Chain)]
        self._by_id = {series.spec.id: series for series in self.series}
        self._read_steps()
        self.steps = [step for chain in self.chains for step in chain.steps]
        self.parts = [part for chain in self.chains for part in chain.parts]
        self.stored = [stored for chain in self.chains for stored in self._read_stored(chain)]
        self.occurrences: list[Occurrence] = []
        self.events: list[CalendarEvent] = []
        self._read_events()
        self.blocks: list[Block] = sorted([*self.events, *self.parts], key=lambda block: block.start)
        self._starts = [block.start for block in self.blocks]
        self._longest = max((block.length for block in self.blocks), default=timedelta())

    @cached_property
    def by_priority(self) -> PlanFacts:
        """The plan that strict priority gives, before any chain is served early to save a deadline."""
        strict = solve(replace(self.problem, limits=replace(self.problem.limits, tries=0)))
        return PlanFacts(len(strict.unplaceable), len(strict.late))

    def all(self, kind: str) -> Sequence[object]:
        """Every thing of one kind, for `for part p` without a list."""
        if kind in {"interval", "label"}:
            return self.intervals if kind == "interval" else self.labels
        things: dict[str, Sequence[object]] = {
            "series": self.series,
            "chain": self.chains,
            "step": self.steps,
            "block": self.blocks,
            "event": self.events,
            "part": self.parts,
            "occurrence": self.occurrences,
            "stored": self.stored,
        }
        return things[kind]

    def around(self, start: datetime, end: datetime) -> list[Block]:
        """The events and parts that share time with [start, end)."""
        first = bisect_left(self._starts, start - self._longest)
        return [block for block in self.blocks[first : bisect_left(self._starts, end)] if block.end > start]

    def trial(self, thing: Part | Step) -> Part:
        """A part to try other times with: this one, or the work a step still needs after the parts it keeps."""
        if isinstance(thing, Part):
            part = copy(thing)
            part.origin = thing
        else:
            own = thing.parts
            before = own[-1].behind if own else sum(len(step.parts) for step in thing.earlier)
            part = Part(self, thing.chain, self.now, self.now, chain=thing.chain, step=thing)
            part.before = part.behind = before
        part.done = part.pinned = part.frozen = part.no_room = False
        return part

    # --- labelled time: every moment has a label, and what you didn't give one is free time

    @cached_property
    def free_time(self) -> Label:
        taken = [event for event in self.events if event.has_time]
        begin = self.at(self.day(min([self.now, *(event.start for event in taken)])), time.min)
        end = self.at(self.day(self.horizon) + timedelta(days=1), time.min)
        return self._free("free time", begin, end, [(event.start, event.end) for event in taken])

    def _free(
        self,
        name: str,
        begin: datetime,
        end: datetime,
        taken: list[tuple[datetime, datetime]],
        hours: tuple[time | None, time | None] = (None, None),
        days: str = "0123456",
    ) -> Label:
        """What is left of each day between its hours. (Free time never runs past midnight.)"""
        label = Label(name)
        taken = sorted(taken)
        first, day = 0, self.day(begin)
        while (opens := self.at(day, hours[0] or time.min)) < end:
            midnight = self.at(day + timedelta(days=1), time.min)
            closes = midnight if hours[1] is None else self.at(day, hours[1])
            cursor = opens if str(day.weekday()) in days else closes
            for start, stop in taken[first:]:
                if start >= closes or cursor >= closes:
                    break
                if start > cursor:
                    label.intervals.append(self._interval(label, cursor, start))
                cursor = max(cursor, stop)
            if cursor < closes:
                label.intervals.append(self._interval(label, cursor, closes))
            while first < len(taken) and taken[first][1] <= midnight:
                first += 1
            day += timedelta(days=1)
        return label

    def _interval(self, label: Label, start: datetime, end: datetime) -> Interval:
        return Interval(self, Series(self, FREE, 0, 0), start, end, label=label)

    def label_for(self, chain: Chain) -> Label:
        """Free time, or a label of its own for a chain that may only use some days or hours of it."""
        asked = (chain.days, chain.window_start, chain.window_end)
        if asked == ("0123456", None, None):
            return self.free_time
        if asked not in self._own_labels:
            opens, closes = (f"{clock or time.min:%H:%M}" for clock in asked[1:])
            days = "" if chain.days == "0123456" else f" on {', '.join(calendar.day_abbr[int(d)] for d in chain.days)}"
            free = self.free_time.intervals
            begin, end = (free[0].start, free[-1].end) if free else (self.now, self.now)
            taken = [(event.start, event.end) for event in self.events if event.has_time]
            name = f"free time{days} {opens}-{closes}"
            self._own_labels[asked] = self._free(name, begin, end, taken, (asked[1], asked[2]), chain.days)
        return self._own_labels[asked]

    def interval_at(self, moment: datetime, chain: Chain) -> Interval | None:
        for event in self.around(moment, moment + timedelta(microseconds=1)):
            if isinstance(event, CalendarEvent) and event.has_time:
                return self._labelled[id(event)]
        return chain.label.holding(moment) or self.free_time.holding(moment)

    @cached_property
    def _labelled(self) -> dict[int, Interval]:
        """The interval each event is. Events with one title share a label."""
        labels: dict[str, Label] = {}
        found: dict[int, Interval] = {}
        for event in self.events:
            title = event.series.spec.title
            label = labels.setdefault(title, Label(title, event.series.draining))
            found[id(event)] = Interval(
                self,
                event.series,
                event.start,
                event.end,
                label=label,
                asked_start=event.moved_to or event.given_start,
                asked_length=event.resized_to or event.given_length,
                dropped=event.overridden,
            )
        for lost in self.occurrences:
            if lost.event is None and not lost.cancelled:
                title = lost.series.spec.title
                label = labels.setdefault(title, Label(title, lost.series.draining))
                found[id(lost)] = Interval(self, lost.series, lost.key, lost.key, label=label, dropped=True)
        for interval in sorted(found.values(), key=lambda i: i.start):
            interval.label.intervals.append(interval)
        return found

    @cached_property
    def intervals(self) -> list[Interval]:
        """All of your time, in order."""
        every = sorted([*self._labelled.values(), *self.free_time.intervals], key=lambda interval: interval.start)
        reached: datetime | None = None
        for interval in every:
            if interval.has_time:
                interval.taken_until = reached
                reached = max(reached or interval.end, interval.end)
        return every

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

    def open_days(self, chain: Chain, first: date, until: datetime) -> int:
        """The weekdays a chain may use, from `first` to the day `until` is on (which doesn't count at 00:00)."""
        span = (self.day(until - timedelta(microseconds=1)) - first).days + 1
        return sum(str((first + timedelta(days=n)).weekday()) in chain.days for n in range(max(0, span)))

    def say(self, moment: datetime) -> str:
        local = moment.astimezone(self.tz)
        return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"

    # --- reading the problem and the plan

    def _read_series(self) -> list[Series]:
        waits = prepare(self.problem).waits
        ranked = serving_order(list(self.problem.series), waits)
        turns = {pk: turn for turn, pk in enumerate(self.solved.order, start=1)}
        found: dict[int, Series] = {
            spec.id: (Chain if spec.is_chain else Series)(self, spec, rank, turns[spec.id])
            for rank, spec in enumerate(ranked, start=1)
        }
        chains = {pk: chain for pk, chain in found.items() if isinstance(chain, Chain)}
        for pk, series in found.items():
            needs, frontier = set[int](), set(waits[pk])
            while frontier:
                needs |= frontier
                frontier = {need for other in frontier for need in waits[other]} - needs
            series.waits_for = [chains[need] for need in sorted(waits[pk])]
            series.needs = [chains[need] for need in sorted(needs)]
            for need in series.waits_for:
                need.waited_by += [series] if isinstance(series, Chain) else []
        for series in found.values():
            followers = [other.priority for other in found.values() if any(need is series for need in other.needs)]
            series.standing = max([series.priority, *followers])
        return list(found.values())

    def _read_steps(self) -> None:
        shown: dict[int, list[Event]] = {}
        for event in self.solved.events:
            if event.step_id is not None:
                shown.setdefault(event.step_id, []).append(event)
        for spec in sorted(self.problem.steps, key=lambda s: s.position):
            chain = self._by_id[spec.series_id]
            assert isinstance(chain, Chain)
            placement = self.solved.placements[spec.id]
            step = Step(chain, spec, placement.late, placement.unplaceable)
            chain.steps.append(step)
            step.parts += [
                self._part(chain, step, planned, number, shown.get(spec.id, []))
                for number, planned in enumerate(placement.parts, start=1)
            ]
            self._batches(step)
            for part in step.parts:
                part.before = len(chain.parts)
                part.behind = part.before + 1
                chain.parts.append(part)

    def _part(self, chain: Chain, step: Step, planned: PartPlan, number: int, shown: list[Event]) -> Part:
        return Part(
            self,
            chain,
            _sure(planned.start),
            _sure(planned.end),
            planned.why,
            chain=chain,
            step=step,
            done=planned.done,
            pinned=planned.pinned,
            frozen=not planned.pinned and planned.why.startswith("frozen"),  # only its explanation says so
            no_room=planned.no_room,
            late=planned.late,
            shown=any(event.part == number and event.start == planned.start for event in shown),
        )

    @staticmethod
    def _batches(step: Step) -> None:
        """What one search placed: the parts between two that were already held."""
        batch: list[Part] = []
        for part in step.parts:
            if part.fixed or part.frozen:
                part.batch, batch = [part], []
            else:
                batch.append(part)
                part.batch = batch

    def _read_stored(self, chain: Chain) -> list[Stored]:
        found: list[Stored] = []
        for step in chain.steps:
            became = {p.pk: n for n, p in enumerate(self.solved.placements[step.spec.id].parts) if p.pk is not None}
            for spec in sorted((p for p in self.problem.parts if p.step_id == step.spec.id), key=lambda p: p.index):
                part = step.parts[became[spec.id]] if spec.id in became else None
                found.append(Stored(step, spec, part, found))
        return found

    def _read_events(self) -> None:
        changes = {(change.series_id, _sure(change.original_start)): change for change in self.problem.changes}
        shown: dict[tuple[int, datetime], list[Event]] = {}
        for event in self.solved.events:
            if event.step_id is None:
                shown.setdefault((event.series_id, _sure(event.key or event.start)), []).append(event)
        inputs = prepare(self.problem)
        for series in self.series:
            if series.is_chain:
                continue
            for slot in slots(series.spec, inputs.lo, inputs.hi, self.tz, self.problem.retimes):
                where = (series.spec.id, _sure(slot.key))
                change = changes.get(where)
                events = [self._event(series, event, slot, change) for event in shown.pop(where, [])]
                cancelled = change is not None and change.moved_to is None
                self.occurrences.append(Occurrence(series, where[1], cancelled, events[0] if events else None))
                self.events += events
        # events no series gives: they have no given start, which is what the rulebook holds against them
        self.events += [
            CalendarEvent(self, self._by_id[pk], _sure(event.start), _sure(event.end), event.why)
            for (pk, _), extra in shown.items()
            for event in extra
        ]

    def _event(self, series: Series, event: Event, slot: Slot, change: OccurrenceChange | None) -> CalendarEvent:
        moved = change is not None and is_moved(change, slot.key)
        resized = change.duration_minutes if change is not None else None
        return CalendarEvent(
            self,
            series,
            _sure(event.start),
            _sure(event.end),
            event.why,
            given_start=_sure(slot.start),
            given_length=slot.length,
            moved_to=utc(change.moved_to) if change is not None and moved else None,
            resized_to=timedelta(minutes=resized) if resized else None,
            overridden=event.suppressed,
            reported=sum((stop - begin for begin, stop, _ in event.overlaps), timedelta()),
        )
