"""Lays a week of occurrences out as a calendar grid: seven day columns, 06:00 to 24:00, with every block
sized in proportion to its duration. Pure: no queries, nothing stored."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from ..models import Series
from .scheduler import NO_LIMITS, Limits, Occurrence

DAY_START = 6 * 60  # the grid starts at 06:00 ...
DAY_END = 24 * 60  # ... and ends at midnight; minutes since local midnight
SPAN = DAY_END - DAY_START
HOURS = list(range(DAY_START // 60, DAY_END // 60))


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
    editable: bool = (
        False  # you can move, resize or finish it: not finished (overridden is fine), and not over unless pinned
    )
    rest: int = 0  # minutes of rest it earns before the next draining block (0: it is not draining)

    @property
    def rest_top(self) -> float:
        """Where its rest strip starts: where the block ends."""
        return (self.finish - DAY_START) / SPAN * 100

    @property
    def rest_height(self) -> float:
        """The part of its rest that falls on this day (0 when there is none, or the block runs on)."""
        if not self.rest or self.runs_on:
            return 0
        return (min(self.finish + self.rest, DAY_END) - self.finish) / SPAN * 100

    @property
    def faded(self) -> bool:
        return self.occurrence.suppressed

    @property
    def overlapping(self) -> bool:
        """Partly under something of higher priority: it keeps its time until you shorten, move or skip it."""
        return bool(self.occurrence.overlaps) and not self.occurrence.suppressed

    @property
    def top(self) -> float:
        return (self.begin - DAY_START) / SPAN * 100

    @property
    def height(self) -> float:
        return (self.finish - self.begin) / SPAN * 100

    @property
    def left(self) -> float:
        return self.lane * 100 / self.lanes

    @property
    def width(self) -> float:
        return 100 / self.lanes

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
    blocks: list[Block] = field(default_factory=list)  # faded ones first: they sit behind
    today: bool = False
    now_top: float | None = None  # where the "now" line goes, in percent, on today's column


@dataclass
class Week:
    monday: date
    days: list[Day]
    hours: list[int]

    @property
    def hour_marks(self) -> list[tuple[int, float]]:
        """Each hour with the exact percentage where its line sits."""
        return [(hour, (hour * 60 - DAY_START) / SPAN * 100) for hour in self.hours]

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
    """Minutes of rest a draining block earns (finished parts count; an overridden block, or one
    without room, earns none)."""
    if not occurrence.series.draining or occurrence.suppressed or occurrence.no_room:
        return 0
    return round(limits.rest_for(occurrence.end - occurrence.start).total_seconds() / 60)


def _editable(occurrence: Occurrence, now: datetime, movable: Collection[int]) -> bool:
    # an overridden event stays editable: you may move it out of the way, resize or skip it
    if occurrence.done:
        return False
    if occurrence.step is not None:
        # a pinned part stays where you put it, even once its time is over: it still needs ticking off; one without
        # room before a pin is yours to place or tick, wherever that pin is
        return occurrence.part_pk in movable and (occurrence.end > now or occurrence.pinned or occurrence.no_room)
    # an imported event is Google's: you change it there
    return occurrence.series.kind != Series.Kind.CHAIN and not occurrence.series.imported and occurrence.end > now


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
    today = now.astimezone(tz).date()
    local_now = now.astimezone(tz)
    now_minutes = local_now.hour * 60 + local_now.minute
    days: list[Day] = []
    placed = [(o, o.start.astimezone(tz), o.end.astimezone(tz)) for o in occurrences]
    for offset in range(7):
        day = monday + timedelta(days=offset)
        day_start = datetime.combine(day, time.min, tzinfo=tz)
        day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
        column = Day(
            date=day,
            today=day == today,
            now_top=(now_minutes - DAY_START) / SPAN * 100
            if day == today and DAY_START <= now_minutes < DAY_END
            else None,
        )
        for occurrence, start, end in placed:
            if end <= day_start or start >= day_end:
                continue
            begin = 0 if start < day_start else start.hour * 60 + start.minute
            finish = DAY_END if end >= day_end else end.hour * 60 + end.minute
            shown_begin, shown_finish = max(begin, DAY_START), min(finish, DAY_END)
            if shown_finish <= shown_begin:
                continue
            column.blocks.append(
                Block(
                    occurrence=occurrence,
                    begin=shown_begin,
                    finish=shown_finish,
                    from_before=start < day_start or begin < DAY_START,
                    runs_on=end > day_end,
                    over=occurrence.step is None and occurrence.end <= now,
                    editable=_editable(occurrence, now, movable),
                    rest=_rest(occurrence, limits),
                )
            )
        _lanes(column.blocks)  # overridden ones too: side by side, so you can still open and change them
        column.blocks.sort(key=lambda block: (not block.faded, block.begin))  # faded first, so they sit behind
        days.append(column)
    return Week(monday=monday, days=days, hours=HOURS)
