"""What the solver is asked to plan: plain values, with no database behind them."""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from enum import StrEnum

DEFAULT_HORIZON = timedelta(days=365)  # nothing is placed further ahead than this
LOOKBACK = timedelta(days=30)  # past occurrences kept for display
SLOT_SECONDS = 300  # step starts are rounded up to 5 minutes
SLOT = timedelta(seconds=SLOT_SECONDS)
FULL_BLOCK = timedelta(hours=2)  # the most effort one block earns rest for, however long it may be
LONG_AGO = datetime.min.replace(tzinfo=UTC)


class Kind(StrEnum):
    SINGLE = "single"  # one event
    RECURRING = "recurring"  # events from a recurrence rule
    CHAIN = "chain"  # ordered steps the solver places
    BUSY = "busy"  # events at times given one by one


@dataclass(frozen=True)
class Limits:
    """How long one part may be (of any chain), how much draining chain work a day holds (`daily`, or a day's own
    budget in `days`), and the rest a draining block earns before the next one."""

    block: timedelta | None = None  # the longest single part
    daily: timedelta | None = None  # the most in one local day
    rest_per_hour: int = 0  # minutes of rest earned per hour of effort
    full_block: timedelta = FULL_BLOCK  # the most effort that earns rest (less when `block` is shorter)
    freeze: timedelta = timedelta()  # parts starting within this of now keep their time (0: off)
    days: Mapping[date, timedelta] = field(default_factory=dict, hash=False)  # local days with a budget of their own

    def daily_on(self, day: date) -> timedelta | None:
        """The most draining chain work on one local day (None: no limit)."""
        return self.days.get(day, self.daily)

    @property
    def tiring(self) -> timedelta:
        """The most effort that counts for rest: a full block, or the longest block when that is shorter."""
        return min(self.full_block, self.block or self.full_block)

    def rest_for(self, length: timedelta) -> timedelta:
        """Rest after a draining block of `length`. Nothing drains more than a full block, so a long fixed event
        (Work) or a longer block counts as at most `tiring`. Rounded up to the 5-minute grid."""
        if self.rest_per_hour <= 0:
            return timedelta()
        effort = min(length, self.tiring)
        slots = math.ceil(effort.total_seconds() / 60 * self.rest_per_hour / 60 / (SLOT_SECONDS / 60))
        return timedelta(seconds=slots * SLOT_SECONDS)


NO_LIMITS = Limits()


@dataclass(frozen=True)
class Label:
    """A name for time that says where the chains assigned to it may go. It covers the occurrences of the events that
    carry it, or (`all_time`) everything but the times of the labels `outside`. It takes no time itself."""

    id: int
    name: str
    all_time: bool = False
    outside: tuple[Label, ...] = ()  # only labels with times of their own


@dataclass(frozen=True)
class Stretch:
    """Time that is taken, given as it is instead of by a rule."""

    start: datetime
    end: datetime
    why: str = ""  # said of its event


@dataclass(frozen=True)
class SeriesSpec:
    """Something on the calendar. Single and recurring series use `start`, `duration_minutes`, `rrule` and
    `until`, busy ones `times`; chains use the label, the weekdays, `not_before`, `deadline` and `spread`."""

    id: int
    title: str
    kind: Kind
    priority: int = 0  # higher is served first
    created_at: datetime = LONG_AGO  # breaks ties in priority: the older first
    draining: bool = False  # lives under the energy economy (`Limits`)
    start: datetime | None = None
    duration_minutes: int | None = None
    rrule: str = ""  # RFC 5545, recurring only
    until: datetime | None = None  # the last start of a bound stream
    times: tuple[Stretch, ...] = ()  # busy only: they don't overlap
    allowed_weekdays: str = "0123456"  # digits 0 (Monday) to 6 (Sunday) a step may start on
    not_before: datetime | None = None
    deadline: datetime | None = None
    spread: bool = False  # light days up to the deadline, though the work isn't draining
    label: Label | None = (
        None  # a chain: where it may go (None: anywhere); single and recurring: it is time of this label
    )

    @property
    def is_chain(self) -> bool:
        return self.kind == Kind.CHAIN

    @property
    def is_label_time(self) -> bool:
        """Not an event: it takes no time, and only says where the chains with its label may go."""
        return self.label is not None and not self.is_chain


@dataclass(frozen=True)
class StepSpec:
    """One step of a chain. `start`/`end` are where the last plan put it (a finished step without parts keeps
    them)."""

    id: int
    series_id: int
    position: int  # 1 is the first step
    title: str = ""
    duration_minutes: int = 60
    done_at: datetime | None = None
    start: datetime | None = None
    end: datetime | None = None
    splittable: bool = False
    min_part_minutes: int = 30
    not_before: datetime | None = None
    pinned_not_before: datetime | None = None  # set by moving the step by hand
    deadline: datetime | None = None

    @property
    def length(self) -> timedelta:
        return timedelta(minutes=self.duration_minutes)


@dataclass(frozen=True)
class PartSpec:
    """A stored piece of a step, from an earlier plan or put somewhere by you (`pinned`)."""

    id: int
    step_id: int
    index: int
    start: datetime
    end: datetime
    done_at: datetime | None = None
    pinned: bool = False  # you put it here: it stays, whatever is there
    no_room: bool = False  # it had no time in that plan: only its length and its place in the step count

    @property
    def length(self) -> timedelta:
        return self.end - self.start


@dataclass(frozen=True)
class OccurrenceChange:
    """One occurrence of a single or recurring series that you changed: cancelled (no `moved_to`), moved
    (`moved_to` is another time) or resized (`duration_minutes`). `original_start` is the rule's start."""

    id: int
    series_id: int
    original_start: datetime
    moved_to: datetime | None = None
    duration_minutes: int | None = None


@dataclass(frozen=True)
class Retime:
    """A change of time for "this and following" occurrences: from the occurrence whose rule start is
    `effective_from` on, each starts `shift_minutes` of wall-clock time away and lasts `duration_minutes`."""

    series_id: int
    effective_from: datetime
    shift_minutes: int
    duration_minutes: int


@dataclass(frozen=True)
class Problem:
    """Everything one plan is made from."""

    now: datetime
    tz: tzinfo  # local time: days and the daily budget follow it
    series: Sequence[SeriesSpec]
    steps: Sequence[StepSpec] = ()
    parts: Sequence[PartSpec] = ()
    changes: Sequence[OccurrenceChange] = ()
    retimes: Sequence[Retime] = ()
    dependencies: Sequence[tuple[int, int]] = ()  # (chain, chain it waits for)
    limits: Limits = NO_LIMITS
    horizon: timedelta = DEFAULT_HORIZON


@dataclass
class Inputs:
    """A problem, indexed."""

    series: dict[int, SeriesSpec]
    steps: dict[int, list[StepSpec]]  # series id -> its steps
    parts: dict[int, list[PartSpec]]  # step id -> its stored parts, by index
    occurrence_changes: dict[tuple[int, datetime], OccurrenceChange]  # (series id, rule start) -> your change
    retimes: list[Retime]  # "this and following" changes of time
    waits: dict[int, set[int]]  # chain id -> the chains it waits for
    chains: set[int]  # ids of the chains
    now: datetime
    lo: datetime  # the first occurrence worth listing
    hi: datetime  # the horizon: nothing is placed after this
    tz: tzinfo
    limits: Limits

    def title(self, series_id: int) -> str:
        series = self.series.get(series_id)
        return series.title if series is not None else ""


def prepare(problem: Problem) -> Inputs:
    steps: dict[int, list[StepSpec]] = defaultdict(list)
    for step in problem.steps:
        steps[step.series_id].append(step)
    parts: dict[int, list[PartSpec]] = defaultdict(list)
    for part in sorted(problem.parts, key=lambda p: p.index):
        parts[part.step_id].append(part)
    chains = {series.id for series in problem.series if series.is_chain}
    waits: dict[int, set[int]] = {series.id: set() for series in problem.series}
    for chain, needs in problem.dependencies:
        if chain in chains and needs in chains and chain != needs:
            waits[chain].add(needs)
    return Inputs(
        series={series.id: series for series in problem.series},
        steps=steps,
        parts=parts,
        occurrence_changes={(change.series_id, change.original_start): change for change in problem.changes},
        retimes=list(problem.retimes),
        waits=waits,
        chains=chains,
        now=problem.now,
        lo=problem.now - LOOKBACK,
        hi=problem.now + problem.horizon,
        tz=problem.tz,
        limits=problem.limits,
    )
