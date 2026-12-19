"""What the solver returns: where everything goes, and why."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .problem import NO_LIMITS, Limits


@dataclass(frozen=True)
class Event:
    """One block on the calendar: an occurrence of a single or recurring series, or a part of a chain step."""

    series_id: int
    start: datetime
    end: datetime
    suppressed: bool = False  # something of higher priority holds all of its time: it takes none
    step_id: int | None = None
    part: int = 1  # of a step: 1-based number of this part...
    parts: int = 1  # ...out of this many
    late: bool = False  # a step that ends after its deadline, or has no room before later work you pinned
    no_room: bool = False  # the latter: it takes no time, and stands right before that pin only to be seen
    done: bool = False  # a finished part
    moved_from: datetime | None = None  # an occurrence moved by hand: where it was
    key: datetime | None = None  # an occurrence: the start its rule gives (what pages post)
    natural_minutes: int = 0  # ...and the length it has unless you resized this one
    change_id: int | None = None  # the `OccurrenceChange` behind it, if any
    part_id: int | None = None  # the stored part of a step this is, if it has one
    pinned: bool = False  # you put it here (a part, or an occurrence you moved): it stays where it is
    why: str = ""  # why it is where it is
    overlaps: tuple[tuple[datetime, datetime, str], ...] = ()  # an occurrence partly under something placed
    # before it by priority: those stretches (and what holds each); it keeps the rest of its time


@dataclass(frozen=True)
class PartPlan:
    start: datetime
    end: datetime
    done: bool = False
    pk: int | None = None  # the stored part this one reuses, if any
    pinned: bool = False  # you put it here
    why: str = ""  # why it is where it is
    late: bool = False  # ends after the step's deadline (a split step is late only on its later parts), or...
    no_room: bool = False  # ...doesn't fit before later work you pinned: it takes no time, see `Event.no_room`

    @property
    def length(self) -> timedelta:
        return self.end - self.start


@dataclass(frozen=True)
class Placement:
    """Where one step goes."""

    start: datetime | None  # the start of its first part that has time (None: no part has)
    end: datetime | None  # the end of its last one
    unplaceable: bool = False
    parts: tuple[PartPlan, ...] = ()
    late: bool = False
    reason: str = ""  # why it is unplaceable, when that is more than "no free slot", or has no room before a pin


@dataclass
class Plan:
    events: list[Event] = field(default_factory=list)  # by start; chain steps included
    placements: dict[int, Placement] = field(default_factory=dict)  # step id -> where it went
    unplaceable: list[int] = field(default_factory=list)  # steps that fit nowhere within the horizon
    late: list[int] = field(
        default_factory=list
    )  # steps that end after their deadline, or with work that has no room before a later pin
    order: list[int] = field(default_factory=list)  # series ids as they were served: each took what was left
    waiting_for: dict[int, list[int]] = field(default_factory=dict)  # chain id -> the chains it waits for
    limits: Limits = NO_LIMITS  # what the plan was made with (the pages show the daily budget)
    capacity: dict[int, tuple[timedelta, timedelta]] = field(
        default_factory=dict
    )  # chain -> (work left, free time) before its deadline
    notes: dict[int, list[str]] = field(default_factory=dict)  # chain -> why it is late, and what was tried
