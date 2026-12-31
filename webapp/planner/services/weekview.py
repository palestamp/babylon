"""Lays a week of occurrences out as a calendar grid: seven day columns, 06:00 to 24:00, with every block
sized in proportion to its duration. Pure: no queries, nothing stored."""

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from ..models import Series
from ..solver import in_minutes
from ..solver.explain import hm
from .amounts import Left
from .scheduler import NO_LIMITS, LabelOccurrence, Limits, Occurrence

DAY_START = 6 * 60  # the grid starts at 06:00 ...
DAY_END = 24 * 60  # ... and ends at midnight; minutes since local midnight
SPAN = DAY_END - DAY_START
HOURS = list(range(DAY_START // 60, DAY_END // 60))


def _height(minutes: float) -> float:
    """A stretch of time in percent of the grid's height."""
    return minutes / SPAN * 100


@dataclass(kw_only=True)
class Span:
    """A stretch of a day column."""

    begin: int  # minutes since local midnight, clipped to the grid
    finish: int
    from_before: bool  # it started before this day or before 06:00
    runs_on: bool  # it carries on after this day
    lane: int = 0
    lanes: int = 1
    over: bool = False  # it has ended (a part of a chain never: it is finished or not)
    editable: bool = False  # you can move or resize it: a finished part always, else not over unless pinned
    id: str = ""  # what the page calls it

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


@dataclass(kw_only=True)
class LabelBlock(Span):
    """Where a label lies on this day."""

    occurrence: LabelOccurrence


@dataclass(kw_only=True)
class Block(Span):
    """One occurrence (or the part of it that falls on this day) as a rectangle in a day column."""

    occurrence: Occurrence
    waits: bool = False  # its step has a "not before" of yours that still lies ahead
    split: bool = False  # its step has other unfinished parts: a move can be about all of them
    work_left: Left | None = None  # what its step has left in its own unit, on the part you can finish some of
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
    def name(self) -> str:
        """What its card leads with: the step for a chain (its cards would all start the same), else the event."""
        occurrence = self.occurrence
        if occurrence.assumed:
            return "Calendar not read"  # no meeting, so not to be taken for one
        if occurrence.kept:
            return "Kept free"
        if occurrence.meeting is not None and occurrence.meeting.title:
            return occurrence.meeting.title
        return occurrence.series.title if occurrence.step is None else occurrence.step.title

    @property
    def context(self) -> str:
        """The chain a step belongs to, unless the step's own name already starts with it ("Ulysses 13"), or where a
        meeting is."""
        occurrence = self.occurrence
        if occurrence.meeting is not None:
            return occurrence.meeting.location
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
            return self.name if occurrence.meeting is not None or occurrence.kept else occurrence.series.title
        label = f"{occurrence.series.title} – {occurrence.step.position}. {occurrence.step.title}"
        return f"{label} ({occurrence.part}/{occurrence.parts})" if occurrence.parts > 1 else label


@dataclass
class Day:
    date: date
    blocks: list[Block] = field(default_factory=list)  # by start
    early: list[Block] = field(default_factory=list)  # over by 06:00, so not on the grid: named in the day's head
    label_times: list[LabelBlock] = field(default_factory=list)  # where your labels lie: under the blocks, in own lanes
    today: bool = False
    now_top: float | None = None  # where the "now" line goes, in percent, on today's column
    budget: int | None = None  # the most draining chain work this day, in minutes (None: no limit)
    own_budget: bool = False  # the day has a budget of its own, not the usual one
    drained: int = 0  # minutes of draining chain work planned this day (by start, like the planner counts it)

    @property
    def label_lanes(self) -> int:
        """How many labels lie next to each other at most."""
        return max((block.lanes for block in self.label_times), default=0)

    @property
    def energy(self) -> str:
        """The day's draining work, and what it may be: "4 h 30 min / 5 h"."""
        used = hm(timedelta(minutes=self.drained))
        if self.budget is None:
            return f"{used} · no limit"
        if self.budget == 0:
            return f"{used} · none allowed"
        return f"{used} / {hm(timedelta(minutes=self.budget))}"

    @property
    def energy_fill(self) -> int | None:
        """How full the day's meter is, in percent (None: there is nothing to fill)."""
        return min(100, round(100 * self.drained / self.budget)) if self.budget else None

    @property
    def energy_over(self) -> str:
        """How far over its budget the day is, or ""."""
        if self.budget is None or self.drained <= self.budget:
            return ""
        return f"{hm(timedelta(minutes=self.drained - self.budget))} over"


@dataclass
class Entry:
    """A line of the Today list: what is on now or still to come today."""

    block: Block
    current: bool  # it is on now
    missed: bool  # your own pinned part, whose time is over, and not ticked off


def agenda(day: Day, now: datetime) -> list[Entry]:
    """What is left of `day`, by start: what hasn't ended, and pinned work that still needs ticking off."""
    entries = []
    for block in [*day.early, *day.blocks]:
        occurrence = block.occurrence
        missed = occurrence.end <= now and occurrence.step is not None and occurrence.pinned
        if occurrence.done or (occurrence.end <= now and not missed):
            continue
        current = not missed and not occurrence.no_room and occurrence.start <= now
        entries.append(Entry(block, current, missed))
    return sorted(entries, key=lambda entry: entry.block.occurrence.start)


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
    if not occurrence.series.draining or occurrence.no_room:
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


def _lanes(blocks: Sequence[Span]) -> None:
    """Put blocks that overlap in time side by side: each group of overlapping blocks shares the width."""
    group: list[Span] = []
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


def _on(day: date, start: datetime, end: datetime) -> tuple[int, int, bool, bool] | None:
    """What of a time the column of a day shows, if any: from and until when, and whether it began before or runs on."""
    day_start = datetime.combine(day, time.min, tzinfo=start.tzinfo)
    day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=start.tzinfo)
    if end <= day_start or start >= day_end:
        return None
    begin = 0 if start < day_start else start.hour * 60 + start.minute
    finish = DAY_END if end >= day_end else end.hour * 60 + end.minute
    shown = max(begin, DAY_START), min(finish, DAY_END)
    return (*shown, begin < DAY_START or start < day_start, end > day_end) if shown[0] < shown[1] else None


def _early(day: date, start: datetime, end: datetime) -> bool:
    """Whether it takes time of `day` only before the grid begins."""
    opens = datetime.combine(day, time.min, tzinfo=start.tzinfo)
    return opens < end <= opens.replace(hour=DAY_START // 60) and start < end


def build_week(
    occurrences: Iterable[Occurrence],
    monday: date,
    now: datetime,
    tz: tzinfo,
    movable: Collection[int] = (),
    limits: Limits = NO_LIMITS,
    label_times: Iterable[LabelOccurrence] = (),
    lefts: Mapping[int, Left] | None = None,
) -> Week:
    """The week starting on `monday` (local dates), with `now` marking today's column. `movable` holds the pks
    of the stored parts you can move, `lefts` what is left of steps with a unit of their own, by the part to do next."""
    local_now = now.astimezone(tz)
    today = local_now.date()
    now_minutes = local_now.hour * 60 + local_now.minute
    days: list[Day] = []
    placed = [(o, o.start.astimezone(tz), o.end.astimezone(tz)) for o in occurrences]
    labelled = [(o, o.start.astimezone(tz), o.end.astimezone(tz)) for o in label_times]
    open_parts = Counter(o.step.pk for o, _, _ in placed if o.step is not None and not o.done)
    for offset in range(7):
        day = monday + timedelta(days=offset)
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
            shown = _on(day, start, end)
            early = shown is None and _early(day, start, end)
            if shown is None and not early:
                continue
            begin, finish, before, on = shown or (DAY_START, DAY_START, False, False)
            (column.early if early else column.blocks).append(
                Block(
                    occurrence=occurrence,
                    begin=begin,
                    finish=finish,
                    from_before=before,
                    runs_on=on,
                    over=occurrence.step is None and occurrence.end <= now,
                    editable=_editable(occurrence, now, movable),
                    waits=_waits(occurrence, now),
                    split=not occurrence.done and occurrence.step is not None and open_parts[occurrence.step.pk] > 1,
                    work_left=(lefts or {}).get(occurrence.part_pk or 0),
                    rest=_rest(occurrence, limits),
                )
            )
        for lies, start, end in labelled:
            shown = _on(day, start, end)
            if shown is not None:
                begin, finish, before, on = shown
                over = lies.end <= now
                column.label_times.append(
                    LabelBlock(
                        occurrence=lies,
                        begin=begin,
                        finish=finish,
                        from_before=before,
                        runs_on=on,
                        over=over,
                        editable=not over,
                    )
                )
        column.blocks.sort(key=lambda block: block.begin)
        column.label_times.sort(key=lambda block: block.begin)
        column.early.sort(key=lambda block: block.occurrence.start)
        for n, early_block in enumerate(column.early, start=1):
            early_block.id = f"d{offset + 1}e{n}"
        kinds: list[tuple[str, Sequence[Span]]] = [("b", column.blocks), ("l", column.label_times)]
        for kind, blocks in kinds:
            _lanes(blocks)
            for n, block in enumerate(blocks, start=1):
                block.id = f"d{offset + 1}{kind}{n}"
        days.append(column)
    return Week(monday=monday, days=days, hours=HOURS)
