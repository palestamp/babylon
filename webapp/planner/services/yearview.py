"""Lays twelve months out like a month view of a calendar, with weeks for days: one unbroken run of weeks, five to a
row, each month named on the week that opens it (a week belongs to the month that holds its Thursday); the last row is
filled up with the weeks after. Each chain is a bar over the weeks from its
first part to its last; an event you asked to see here (`Series.show_on_year`, a holiday, say) is a bar over each run
of weeks it takes time in. Bars stack in lanes and carry on into the next row; the
time taken itself (a part, an occurrence) is a darker mark inside. Twelve months from the shown one on. Pure: no
queries, nothing stored."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from itertools import batched

from ..models import Series
from .scheduler import Occurrence
from .weekview import monday_of

MONTHS = 12  # the window holds this many, from the shown one on
COLUMNS = 5  # weeks to a row
WEEK = timedelta(days=7)
JOIN = timedelta(days=1)  # an event's occurrences closer than this read as one stretch (a holiday's days)


def add_months(first: date, months: int) -> date:
    """The first of the month `months` after (or before) the month of `first`."""
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def month_of(monday: date) -> date:
    """The month a week belongs to: the one of its Thursday."""
    return (monday + timedelta(days=3)).replace(day=1)


def _column(n: float) -> float:
    """Where column `n` starts (a fraction: that far into it), in percent of a row."""
    return n * 100 / COLUMNS


@dataclass
class WeekCell:
    monday: date
    current: bool = False
    opens: date | None = None  # the month it opens (or the first one shown)

    @property
    def number(self) -> int:
        return self.monday.isocalendar().week

    @property
    def shaded(self) -> bool:
        """Every other month is tinted, so where one ends and the next begins shows without a line."""
        return month_of(self.monday).month % 2 == 0


@dataclass
class Mark:
    """A part or an occurrence, where it falls in its bar; for an event, possibly a stretch of its occurrences
    (from `occurrence` to `until`)."""

    occurrence: Occurrence
    left: float  # percent of the bar
    width: float
    until: datetime | None = None  # the end of the stretch's last occurrence, when it joins several

    @property
    def end(self) -> datetime:
        return self.until or self.occurrence.end

    @property
    def label(self) -> str:
        occurrence = self.occurrence
        step = occurrence.step
        if step is None:
            return occurrence.series.title
        title = f"{step.position}. {step.title}"
        return f"{title} ({occurrence.part}/{occurrence.parts})" if occurrence.parts > 1 else title


@dataclass
class Entry:
    """What the bars of one series share: a chain, or an event shown on the year."""

    series: Series
    first: datetime  # the start of its first part or occurrence...
    last: datetime  # ...and the end of its last one
    times: int  # how many parts or occurrences
    late: bool = False
    finished: bool = False

    @property
    def chain(self) -> bool:
        return self.series.kind == Series.Kind.CHAIN


@dataclass
class Bar:
    """An entry within one month's row."""

    entry: Entry
    start: int  # its first column...
    end: int  # ...and the one after its last
    from_before: bool  # it carries on from an earlier row (or before the window)
    runs_on: bool  # ...or into a later one
    marks: list[Mark] = field(default_factory=list)
    lane: int = 0

    @property
    def left(self) -> float:
        return _column(self.start)

    @property
    def width(self) -> float:
        return _column(self.end - self.start)


@dataclass
class Row:
    weeks: list[WeekCell]
    bars: list[Bar] = field(default_factory=list)
    now_left: float | None = None  # where the "now" line goes, in percent, in the row that holds this week

    @property
    def lanes(self) -> int:
        return max((bar.lane + 1 for bar in self.bars), default=0)

    @property
    def week_columns(self) -> list[tuple[WeekCell, float]]:
        return [(week, _column(n)) for n, week in enumerate(self.weeks)]


@dataclass
class Year:
    first: date  # the first month shown...
    rows: list[Row]  # ...and the weeks from its first one on, five to a row

    @property
    def last(self) -> date:
        """The last month that has a week shown."""
        return month_of(self.rows[-1].weeks[-1].monday)

    @property
    def previous(self) -> date:
        return add_months(self.first, -MONTHS)

    @property
    def next(self) -> date:
        return add_months(self.first, MONTHS)

    @property
    def entries(self) -> list[Entry]:
        """Each entry once, in the order of its first bar."""
        seen: dict[int, Entry] = {}
        for row in self.rows:
            for bar in row.bars:
                seen.setdefault(bar.entry.series.pk, bar.entry)
        return list(seen.values())


def _lanes(bars: list[Bar]) -> None:
    """Stack the bars of a row: each goes into the first lane that is free over its weeks."""
    ends: list[int] = []
    for bar in sorted(bars, key=lambda b: (b.start, b.start - b.end)):  # earlier first, then longer
        bar.lane = next((i for i, end in enumerate(ends) if end <= bar.start), len(ends))
        if bar.lane == len(ends):
            ends.append(bar.end)
        else:
            ends[bar.lane] = bar.end
    bars.sort(key=lambda b: (b.lane, b.start))


def _weeks(occurrence: Occurrence, tz: tzinfo) -> list[date]:
    """The Mondays of the weeks it takes time in (a part without length: the week it stands in)."""
    first = monday_of(occurrence.start.astimezone(tz).date())
    end = max(occurrence.end - timedelta(microseconds=1), occurrence.start)
    last = monday_of(end.astimezone(tz).date())
    return [first + WEEK * n for n in range((last - first) // WEEK + 1)]


def _runs(times: list[Occurrence], chain: bool, tz: tzinfo) -> list[tuple[date, date]]:
    """The first and last Monday of each bar: one from the first part to the last for a chain, one for every
    run of weeks in a row for an event."""
    weeks = sorted({week for occurrence in times for week in _weeks(occurrence, tz)})
    if chain:
        return [(weeks[0], weeks[-1])]
    runs: list[tuple[date, date]] = []
    for week in weeks:
        if runs and week - runs[-1][1] == WEEK:
            runs[-1] = (runs[-1][0], week)
        else:
            runs.append((week, week))
    return runs


def _stretches(marks: list[Mark]) -> list[Mark]:
    """An event's marks with the ones less than a day apart joined: a holiday's days, not its nights."""
    joined: list[Mark] = []
    for mark in sorted(marks, key=lambda mark: mark.occurrence.start):
        last = joined[-1] if joined else None
        if last is not None and mark.occurrence.start - last.end < JOIN:
            last.width = max(last.width, mark.left + mark.width - last.left)
            last.until = max(last.end, mark.occurrence.end)
        else:
            joined.append(Mark(mark.occurrence, mark.left, mark.width))
    return joined


def _bar(
    entry: Entry, row: Row, columns: list[int], run: tuple[date, date], times: list[Occurrence], tz: tzinfo
) -> Bar:
    start, end = columns[0], columns[-1] + 1
    begin = datetime.combine(row.weeks[start].monday, time.min, tzinfo=tz)
    stop = datetime.combine(row.weeks[end - 1].monday + WEEK, time.min, tzinfo=tz)
    span = (stop - begin).total_seconds()
    marks = []
    for occurrence in times:
        shown_from, shown_to = max(occurrence.start, begin), min(occurrence.end, stop)
        if shown_from < shown_to or begin <= occurrence.start < stop:
            width = max(shown_to - shown_from, timedelta()).total_seconds() / span * 100
            marks.append(Mark(occurrence, (shown_from - begin).total_seconds() / span * 100, width))
    if not entry.chain:
        marks = _stretches(marks)
    return Bar(
        entry=entry,
        start=start,
        end=end,
        from_before=row.weeks[start].monday > run[0],
        runs_on=row.weeks[end - 1].monday < run[1],
        marks=marks,
    )


def build_year(
    occurrences: Iterable[Occurrence], shown: date, now: datetime, tz: tzinfo, finished: Collection[int] = ()
) -> Year:
    """The twelve months from `shown` (any day of the first month) on. `finished` holds the chains with every step
    done: their bars are shown, muted."""
    first = shown.replace(day=1)
    end = add_months(first, MONTHS)
    this_week = monday_of(now.astimezone(tz).date())
    monday = monday_of(first)
    if month_of(monday) < first:
        monday += WEEK
    weeks: list[WeekCell] = []
    while month_of(monday) < end or len(weeks) % COLUMNS:
        opens = month_of(monday) if not weeks or month_of(monday) != month_of(weeks[-1].monday) else None
        weeks.append(WeekCell(monday, current=monday == this_week, opens=opens))
        monday += WEEK
    rows = [Row(list(five)) for five in batched(weeks, COLUMNS, strict=False)]
    for row in rows:
        for n, week in enumerate(row.weeks):
            if week.current:
                row.now_left = _column(n + (now - datetime.combine(week.monday, time.min, tzinfo=tz)) / WEEK)

    by_series: dict[int, list[Occurrence]] = {}
    for occurrence in occurrences:
        if occurrence.takes_time and (occurrence.step is not None or occurrence.series.show_on_year):
            by_series.setdefault(occurrence.series.pk, []).append(occurrence)

    for pk, times in by_series.items():
        times.sort(key=lambda o: o.start)
        entry = Entry(
            series=times[0].series,
            first=times[0].start,
            last=max(o.end for o in times),
            times=len(times),
            late=any(o.late and not o.done for o in times),
            finished=pk in finished,
        )
        for run in _runs(times, entry.chain, tz):
            for row in rows:
                columns = [n for n, week in enumerate(row.weeks) if run[0] <= week.monday <= run[1]]
                if columns:
                    row.bars.append(_bar(entry, row, columns, run, times, tz))
    for row in rows:
        _lanes(row.bars)
    return Year(first=first, rows=rows)
