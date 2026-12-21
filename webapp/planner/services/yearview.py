"""Lays twelve months of chains out as a timeline: one row per chain, a bar from its first part to its last, a tick
for every part and a mark at its deadline. Six months before the shown month and six from it on. Events are left
out: they are where they are, the year is about where the chains go. Pure: no queries, nothing stored."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from ..models import Series
from .scheduler import Occurrence
from .weekview import monday_of

MONTHS_BEFORE = 6  # the window starts this many months before the shown one...
MONTHS = 12  # ...and holds this many


def add_months(first: date, months: int) -> date:
    """The first of the month `months` after (or before) the month of `first`."""
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


@dataclass
class Month:
    first: date
    left: float  # percent of the window
    width: float

    @property
    def week_start(self) -> date:
        """The Monday of the week that holds its first day: where the week page shows it."""
        return monday_of(self.first)


@dataclass
class Tick:
    """A part of a chain's step, at its start."""

    occurrence: Occurrence
    left: float

    @property
    def label(self) -> str:
        occurrence = self.occurrence
        step = occurrence.step
        title = f"{step.position}. {step.title}" if step is not None else occurrence.series.title
        part = f" ({occurrence.part}/{occurrence.parts})" if occurrence.parts > 1 else ""
        return f"{title}{part}"


@dataclass
class ChainRow:
    series: Series
    first: datetime  # the start of its first part in the window...
    last: datetime  # ...and the end of its last one
    left: float
    width: float
    from_before: bool  # it has parts before the window
    runs_on: bool  # ...or after it
    ticks: list[Tick] = field(default_factory=list)
    deadline_left: float | None = None  # its deadline, when that falls in the window
    late: bool = False
    finished: bool = False


@dataclass
class Year:
    first: date  # the first day shown...
    end: date  # ...and the day after the last
    center: date  # the shown month
    months: list[Month]
    rows: list[ChainRow]
    today_left: float | None

    @property
    def previous(self) -> date:
        return add_months(self.center, -MONTHS_BEFORE)

    @property
    def next(self) -> date:
        return add_months(self.center, MONTHS_BEFORE)

    @property
    def last(self) -> date:
        return self.end - timedelta(days=1)


def build_year(
    occurrences: Iterable[Occurrence], center: date, now: datetime, tz: tzinfo, finished: Collection[int] = ()
) -> Year:
    """The twelve months around `center` (any day of the shown month). `finished` holds the chains with every step
    done: their rows are shown, muted."""
    center = center.replace(day=1)
    first, end = add_months(center, -MONTHS_BEFORE), add_months(center, MONTHS - MONTHS_BEFORE)
    begin, stop = datetime.combine(first, time.min, tzinfo=tz), datetime.combine(end, time.min, tzinfo=tz)
    span = (stop - begin).total_seconds()

    def left(moment: datetime) -> float:
        return min(max((moment - begin).total_seconds() / span, 0.0), 1.0) * 100

    months = []
    for n in range(MONTHS):
        month = add_months(first, n)
        start = left(datetime.combine(month, time.min, tzinfo=tz))
        months.append(Month(month, start, left(datetime.combine(add_months(month, 1), time.min, tzinfo=tz)) - start))

    by_chain: dict[int, list[Occurrence]] = {}
    outside: dict[int, set[str]] = {}  # chains with parts before ("before") or after ("after") the window
    for occurrence in occurrences:
        if occurrence.step is None or occurrence.no_room:
            continue
        pk = occurrence.series.pk
        if occurrence.end <= begin:
            outside.setdefault(pk, set()).add("before")
        elif occurrence.start >= stop:
            outside.setdefault(pk, set()).add("after")
        else:
            by_chain.setdefault(pk, []).append(occurrence)

    rows = []
    for pk, parts in by_chain.items():
        series = parts[0].series
        first_start, last_end = min(o.start for o in parts), max(o.end for o in parts)
        row_left = left(first_start)
        deadline = series.deadline
        rows.append(
            ChainRow(
                series=series,
                first=first_start,
                last=last_end,
                left=row_left,
                width=left(last_end) - row_left,
                from_before="before" in outside.get(pk, ()) or first_start < begin,
                runs_on="after" in outside.get(pk, ()) or last_end > stop,
                ticks=[Tick(o, left(o.start)) for o in sorted(parts, key=lambda o: o.start)],
                deadline_left=left(deadline) if deadline is not None and begin <= deadline < stop else None,
                late=any(o.late and not o.done for o in parts),
                finished=pk in finished,
            )
        )
    rows.sort(key=lambda row: (row.first, -row.series.priority, row.series.pk))
    return Year(
        first=first,
        end=end,
        center=center,
        months=months,
        rows=rows,
        today_left=left(now) if begin <= now < stop else None,
    )
