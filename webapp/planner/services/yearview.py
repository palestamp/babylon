"""Lays up to twelve months out, each a section of its weeks (a week belongs to the month that holds its Thursday) in
five slots of one width, so weeks line up from month to month and a month of four leaves the last slot blank. Under
them a line per series: a chain spans the weeks from its first part to its last; an event you asked to see here
(`Series.show_on_year`, a holiday, say) each run of weeks it takes time in. The time taken itself (a part, an
occurrence) is a mark on the span. The months end with the last one that has something in it; empty ones before it
stay. Pure: no queries, nothing stored."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from ..models import Series
from .scheduler import Occurrence
from .weekview import monday_of
from .windows import days_said

MONTHS = 12  # at most this many are shown, and previous / next move by as many
COLUMNS = 5  # slots for the weeks of a month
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
    """Where column `n` starts (a fraction: that far into it), in percent of the five."""
    return n * 100 / COLUMNS


@dataclass
class WeekCell:
    monday: date
    current: bool = False

    @property
    def number(self) -> int:
        return self.monday.isocalendar().week

    @property
    def sunday(self) -> date:
        return self.monday + timedelta(days=6)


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
    def last_moment(self) -> datetime:
        """In its last day: one that ends at midnight takes nothing of the next."""
        return max(self.end - timedelta(microseconds=1), self.occurrence.start)

    @property
    def days(self) -> str:
        return days_said(self.occurrence.start, self.last_moment)

    @property
    def label(self) -> str:
        occurrence = self.occurrence
        step = occurrence.step
        if step is None:
            return occurrence.series.title
        return f"{step.title} · Block {occurrence.part} of {occurrence.parts}" if occurrence.parts > 1 else step.title


@dataclass
class Entry:
    """What the lines of one series share: a chain, or an event shown on the year."""

    series: Series
    first: datetime  # the start of its first part or occurrence...
    last: datetime  # ...and the end of its last one
    times: int  # how many parts or occurrences
    late: bool = False
    finished: bool = False

    @property
    def last_moment(self) -> datetime:
        """In its last day: one that ends at midnight takes nothing of the next."""
        return max(self.last - timedelta(microseconds=1), self.first)

    @property
    def days(self) -> str:
        return days_said(self.first, self.last_moment)

    @property
    def chain(self) -> bool:
        return self.series.kind == Series.Kind.CHAIN


@dataclass
class Bar:
    """A run of weeks of an entry, within one month."""

    left: float  # percent of the five slots
    width: float
    marks: list[Mark]


@dataclass
class Track:
    """An entry's line in one month, with all its separate runs."""

    entry: Entry
    bars: list[Bar]


@dataclass
class Month:
    first: date
    weeks: list[WeekCell]
    tracks: list[Track] = field(default_factory=list)
    now_left: float | None = None  # where the "now" line goes, in percent, in the month that holds this week


@dataclass
class Year:
    first: date  # the first month asked for
    months: list[Month]  # none when there is nothing to show

    @property
    def last(self) -> date:
        """The last month shown, or the end of the searched period when it is empty."""
        return self.months[-1].first if self.months else add_months(self.first, MONTHS - 1)

    @property
    def previous(self) -> date:
        return add_months(self.first, -MONTHS)

    @property
    def next(self) -> date:
        return add_months(self.first, MONTHS)

    @property
    def entries(self) -> list[Entry]:
        """Each entry once, in the order of its first line."""
        return list({track.entry.series.pk: track.entry for month in self.months for track in month.tracks}.values())


def _month(first: date, now: datetime) -> Month:
    monday = monday_of(first + timedelta(days=3))  # the week of its first Thursday
    mondays = [monday + WEEK * n for n in range(COLUMNS)]
    month = Month(first, [WeekCell(day, day == monday_of(now.date())) for day in mondays if month_of(day) == first])
    for n, week in enumerate(month.weeks):
        if week.current:
            month.now_left = _column(n + (now - datetime.combine(week.monday, time.min, tzinfo=now.tzinfo)) / WEEK)
    return month


def _weeks(occurrence: Occurrence, tz: tzinfo) -> list[date]:
    """The Mondays of the weeks it takes time in (a part without length: the week it stands in)."""
    first = monday_of(occurrence.start.astimezone(tz).date())
    end = max(occurrence.end - timedelta(microseconds=1), occurrence.start)
    last = monday_of(end.astimezone(tz).date())
    return [first + WEEK * n for n in range((last - first) // WEEK + 1)]


def _runs(times: list[Occurrence], chain: bool, tz: tzinfo) -> list[tuple[date, date]]:
    """The first and last Monday of each run: one from the first part to the last for a chain, one for every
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


def _bar(entry: Entry, month: Month, columns: list[int], times: list[Occurrence], tz: tzinfo) -> Bar:
    begin = datetime.combine(month.weeks[columns[0]].monday, time.min, tzinfo=tz)
    stop = datetime.combine(month.weeks[columns[-1]].monday + WEEK, time.min, tzinfo=tz)
    span = (stop - begin).total_seconds()
    marks = []
    for occurrence in times:
        # by the local clock, as every day is as wide, also the one when the clocks change
        start, end = occurrence.start.astimezone(tz), occurrence.end.astimezone(tz)
        shown_from, shown_to = max(start, begin), min(end, stop)
        if shown_from < shown_to or begin <= start < stop:
            width = max(shown_to - shown_from, timedelta()).total_seconds() / span * 100
            marks.append(Mark(occurrence, (shown_from - begin).total_seconds() / span * 100, width))
    return Bar(_column(columns[0]), _column(len(columns)), marks if entry.chain else _stretches(marks))


def build_year(
    occurrences: Iterable[Occurrence], shown: date, now: datetime, tz: tzinfo, finished: Collection[int] = ()
) -> Year:
    """The months from `shown` (any day of the first one) on. `finished` holds the chains with every step done: they
    are shown, muted."""
    first = shown.replace(day=1)
    months = [_month(add_months(first, n), now.astimezone(tz)) for n in range(MONTHS)]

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
        runs = _runs(times, entry.chain, tz)
        for month in months:
            spans = [[n for n, week in enumerate(month.weeks) if start <= week.monday <= end] for start, end in runs]
            if bars := [_bar(entry, month, columns, times, tz) for columns in spans if columns]:
                month.tracks.append(Track(entry, bars))
    for month in months:
        month.tracks.sort(key=lambda track: (not track.entry.chain, track.entry.first))  # projects, then events
    while months and not months[-1].tracks:
        months.pop()
    return Year(first, months)
