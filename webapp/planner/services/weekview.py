"""Lays a week of occurrences out as a calendar grid: seven day columns, 06:00 to 24:00, with every block
sized in proportion to its duration. Pure: no queries, nothing stored."""

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from ..models import Series
from ..solver import in_minutes
from .scheduler import NO_LIMITS, Limits, Occurrence

DAY_START = 6 * 60  # the grid starts at 06:00 ...
DAY_END = 24 * 60  # ... and ends at midnight; minutes since local midnight
SPAN = DAY_END - DAY_START
HOURS = list(range(DAY_START // 60, DAY_END // 60))


def _height(minutes: float) -> float:
    """A stretch of time in percent of the grid's height."""
    return minutes / SPAN * 100


@dataclass
class Block:
    """One occurrence (or the part of it that falls on this day) as a rectangle in a day column."""

    occurrence: Occurrence
    begin: int  # minutes since local midnight, clipped to the grid
    finish: int
    from_before: bool  # it started before this day or before 06:00
    runs_on: bool  # it carries on after this day
    lane: int = 0
    lanes: int = 1
    over: bool = False  # a fixed event that has ended
    editable: bool = False  # you can move or resize it: a finished part always, else not over unless pinned
    waits: bool = False  # its step has a "not before" of yours that still lies ahead
    split: bool = False  # its step has other unfinished parts: a move can be about all of them
    id: str = ""  # what the page calls it
    rest: int = 0  # minutes of rest it earns before the next draining block (0: it is not draining)

    @property
    def rest_top(self) -> float:
        """Where its rest strip starts: where the block ends."""
        return _height(self.finish - DAY_START)

    @property
    def rest_height(self) -> float:
        """The part of its rest that falls on this day (0 when there is none, or the block runs on)."""
        if not self.rest or self.runs_on:
            return 0
        return _height(min(self.finish + self.rest, DAY_END) - self.finish)

    @property
    def overlapping(self) -> bool:
        """Under something of higher priority, partly or wholly: it keeps its time until you shorten, move or skip it."""
        return bool(self.occurrence.overlaps)

    @property
    def top(self) -> float:
        return _height(self.begin - DAY_START)

    @property
    def height(self) -> float:
        return _height(self.finish - self.begin)

    @property
    def left(self) -> float:
        return self.lane * 100 / self.lanes

    @property
    def width(self) -> float:
        return 100 / self.lanes

    @property
    def name(self) -> str:
        """What its card leads with: the step for a chain (its cards would all start the same), else the event."""
        occurrence = self.occurrence
        return occurrence.series.title if occurrence.step is None else occurrence.step.title

    @property
    def context(self) -> str:
        """The chain a step belongs to, unless the step's own name already starts with it ("Ulysses 13")."""
        occurrence = self.occurrence
        if occurrence.step is None:
            return ""
        series, step = occurrence.series.title.strip(), occurrence.step.title.strip()
        rest = step[len(series) :]
        if step.casefold().startswith(series.casefold()) and not rest[:1].isalpha():
            return ""
        return series

    @property
    def label(self) -> str:
        occurrence = self.occurrence
        if occurrence.step is None:
            return occurrence.series.title
        label = f"{occurrence.series.title} – {occurrence.step.position}. {occurrence.step.title}"
        return f"{label} ({occurrence.part}/{occurrence.parts})" if occurrence.parts > 1 else label


@dataclass
class Day:
    date: date
    blocks: list[Block] = field(default_factory=list)  # by start
    label_times: list[Block] = field(
        default_factory=list
    )  # where your labels lie: under the blocks, in lanes of their own
    today: bool = False
    now_top: float | None = None  # where the "now" line goes, in percent, on today's column
    budget: int | None = None  # the most draining chain work this day, in minutes (None: no limit)
    own_budget: bool = False  # the day has a budget of its own, not the usual one
    drained: int = 0  # minutes of draining chain work planned this day (by start, like the planner counts it)

    @property
    def label_lanes(self) -> int:
        """How many labels lie next to each other at most."""
        return max((block.lanes for block in self.label_times), default=0)


@dataclass
class Week:
    monday: date
    days: list[Day]
    hours: list[int]

    @property
    def hour_marks(self) -> list[tuple[int, float]]:
        """Each hour with the exact percentage where its line sits."""
        return [(hour, _height(hour * 60 - DAY_START)) for hour in self.hours]

    @property
    def sunday(self) -> date:
        return self.monday + timedelta(days=6)

    @property
    def previous(self) -> date:
        return self.monday - timedelta(days=7)

    @property
    def next(self) -> date:
        return self.monday + timedelta(days=7)


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _rest(occurrence: Occurrence, limits: Limits) -> int:
    """Minutes of rest a draining block earns (finished parts count; one without room earns none)."""
    if not occurrence.series.tires or occurrence.no_room:
        return 0
    return in_minutes(limits.rest_for(occurrence.end - occurrence.start))


def _editable(occurrence: Occurrence, now: datetime, movable: Collection[int]) -> bool:
    if occurrence.done:
        return occurrence.part_pk is not None  # history you can correct: when it happened, and how long it took
    if occurrence.step is not None:
        # a pinned part stays where you put it, even once its time is over: it still needs ticking off; one without
        # room before a pin is yours to place or tick, wherever that pin is
        return occurrence.part_pk in movable and (occurrence.end > now or occurrence.pinned or occurrence.no_room)
    # an imported event is Google's: you change it there
    return occurrence.series.kind != Series.Kind.CHAIN and not occurrence.series.imported and occurrence.end > now


def _waits(occurrence: Occurrence, now: datetime) -> bool:
    """You asked for its step not before a time still ahead (a part you pinned stands where it is anyway)."""
    step = occurrence.step
    if step is None or occurrence.done or occurrence.pinned:
        return False
    return step.pinned_not_before is not None and step.pinned_not_before > now


def _lanes(blocks: list[Block]) -> None:
    """Put blocks that overlap in time side by side: each group of overlapping blocks shares the width."""
    group: list[Block] = []
    lane_ends: list[int] = []
    group_end = 0
    for block in sorted(blocks, key=lambda b: (b.begin, b.finish)):
        if group and block.begin >= group_end:
            for member in group:
                member.lanes = len(lane_ends)
            group, lane_ends = [], []
        lane = next((i for i, end in enumerate(lane_ends) if end <= block.begin), len(lane_ends))
        if lane == len(lane_ends):
            lane_ends.append(block.finish)
        else:
            lane_ends[lane] = block.finish
        block.lane = lane
        group.append(block)
        group_end = max(group_end, block.finish) if len(group) > 1 else block.finish
    for member in group:
        member.lanes = len(lane_ends)


def build_week(
    occurrences: Iterable[Occurrence],
    monday: date,
    now: datetime,
    tz: tzinfo,
    movable: Collection[int] = (),
    limits: Limits = NO_LIMITS,
) -> Week:
    """The week starting on `monday` (local dates), with `now` marking today's column. `movable` holds the pks
    of the stored parts you can move."""
    local_now = now.astimezone(tz)
    today = local_now.date()
    now_minutes = local_now.hour * 60 + local_now.minute
    days: list[Day] = []
    placed = [(o, o.start.astimezone(tz), o.end.astimezone(tz)) for o in occurrences]
    open_parts = Counter(o.step.pk for o, _, _ in placed if o.step is not None and not o.done)
    for offset in range(7):
        day = monday + timedelta(days=offset)
        day_start = datetime.combine(day, time.min, tzinfo=tz)
        day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
        daily = limits.daily_on(day)
        column = Day(
            date=day,
            today=day == today,
            now_top=_height(now_minutes - DAY_START) if day == today and DAY_START <= now_minutes < DAY_END else None,
            budget=in_minutes(daily) if daily is not None else None,
            own_budget=day in limits.days,
            drained=sum(
                occurrence.minutes
                for occurrence, start, _ in placed
                if start.date() == day
                and occurrence.step is not None
                and occurrence.series.draining
                and not occurrence.no_room
            ),
        )
        for occurrence, start, end in placed:
            if end <= day_start or start >= day_end:
                continue
            begin = 0 if start < day_start else start.hour * 60 + start.minute
            finish = DAY_END if end >= day_end else end.hour * 60 + end.minute
            shown_begin, shown_finish = max(begin, DAY_START), min(finish, DAY_END)
            if shown_finish <= shown_begin:
                continue
            (column.label_times if occurrence.series.is_label_time else column.blocks).append(
                Block(
                    occurrence=occurrence,
                    begin=shown_begin,
                    finish=shown_finish,
                    from_before=start < day_start or begin < DAY_START,
                    runs_on=end > day_end,
                    over=occurrence.step is None and occurrence.end <= now,
                    editable=_editable(occurrence, now, movable),
                    waits=_waits(occurrence, now),
                    split=not occurrence.done and occurrence.step is not None and open_parts[occurrence.step.pk] > 1,
                    rest=_rest(occurrence, limits),
                )
            )
        for kind, blocks in (("b", column.blocks), ("l", column.label_times)):
            _lanes(blocks)
            blocks.sort(key=lambda block: block.begin)
            for n, block in enumerate(blocks, start=1):
                block.id = f"d{offset + 1}{kind}{n}"
        days.append(column)
    return Week(monday=monday, days=days, hours=HOURS)
