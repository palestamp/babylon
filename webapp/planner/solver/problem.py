"""What the solver is asked to plan: plain values, with no database behind them."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from enum import StrEnum

DEFAULT_HORIZON = timedelta(days=365)  # nothing is placed further ahead than this
LOOKBACK = timedelta(days=30)  # past occurrences kept for display
SLOT_SECONDS = 300  # step starts are rounded up to 5 minutes
SLOT = timedelta(seconds=SLOT_SECONDS)
MAX_PARTS = 8  # a step is never cut into more pieces than this
FULL_BLOCK = timedelta(hours=2)  # the most one block of effort earns rest for, whatever the block limit
MAX_SPREAD_DAYS = 400  # how far ahead the daily pace of a spread chain looks
MAX_TRIES = 40  # orders tried when a deadline would be missed (each is one full plan)
LONG_AGO = datetime.min.replace(tzinfo=UTC)


class Kind(StrEnum):
    SINGLE = "single"  # one event
    RECURRING = "recurring"  # events from a recurrence rule
    CHAIN = "chain"  # ordered steps the solver places


@dataclass(frozen=True)
class Limits:
    """The energy economy of draining activities: how long one block of work may be, how much a day holds
    (both for chain steps the planner places), and the rest a block earns before the next draining one."""

    block: timedelta | None = None  # the longest single block
    daily: timedelta | None = None  # the most in one local day
    rest_per_hour: int = 0  # minutes of rest earned per hour of effort
    full_block: timedelta = FULL_BLOCK  # the most effort that earns rest when there is no block limit
    tries: int = MAX_TRIES  # chain orders tried when a deadline would be missed
    freeze: timedelta = timedelta()  # parts starting within this of now keep their time (0: off)

    def rest_for(self, length: timedelta) -> timedelta:
        """Rest after a draining block of `length`. Nothing drains more than a full block, so a long fixed
        event (Work) counts as at most `block` (`FULL_BLOCK` when the block limit is off). Rounded up to the
        5-minute grid."""
        if self.rest_per_hour <= 0:
            return timedelta()
        effort = min(length, self.block or self.full_block)
        slots = math.ceil(effort.total_seconds() / 60 * self.rest_per_hour / 60 / (SLOT_SECONDS / 60))
        return timedelta(seconds=slots * SLOT_SECONDS)


NO_LIMITS = Limits()


@dataclass(frozen=True)
class SeriesSpec:
    """Something on the calendar. Single and recurring series use `start`, `duration_minutes`, `rrule` and
    `until`; chains use the window, the weekdays, `not_before`, `deadline` and `spread`."""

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
    allowed_weekdays: str = "0123456"  # digits 0 (Monday) to 6 (Sunday) a step may start on
    window_start: time | None = None  # local time steps start no earlier than
    window_end: time | None = None  # ...and end no later than
    not_before: datetime | None = None
    deadline: datetime | None = None
    spread: bool = False  # pace the steps evenly up to the deadline

    @property
    def is_chain(self) -> bool:
        return self.kind == Kind.CHAIN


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
    tz: tzinfo  # local time: days, windows and the daily budget follow it
    series: Sequence[SeriesSpec]
    steps: Sequence[StepSpec] = ()
    parts: Sequence[PartSpec] = ()
    changes: Sequence[OccurrenceChange] = ()
    retimes: Sequence[Retime] = ()
    dependencies: Sequence[tuple[int, int]] = ()  # (chain, chain it waits for)
    limits: Limits = NO_LIMITS
    horizon: timedelta = DEFAULT_HORIZON
