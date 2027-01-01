"""Your work calendar (`GOOGLE_WORK_CALENDAR_ID`) as the planner plans with it: when it is busy, and nothing more.

It is one series (`Series.Kind.BUSY`) whose events are the `BusyTime`s that `work_sync` reads. They become the solver's
when a plan is made (`WorkCalendar.taken`), because three things about them depend on the rest of the calendar and on now:

* **Counted once.** A meeting you also invited the planner to is an imported series, with a title. Its time is cut out of
  the busy times, whatever they say besides stays taken, and it comes back when the invitation goes.
* **Days off.** Skip the time of the label that covers your working hours (`config.work_hours`), and that whole day is
  free of work, also of meetings that come in later. The `BusyTime`s stay stored, so they are back when you restore it.
* **Never free by mistake.** What was read is trusted for `TRUSTED`. After that nobody knows which meetings are new, so
  all of your working hours that nothing else holds are taken too, until a read works again: those of the label you
  picked (`config.work_hours`), or `USUAL_HOURS`. The age of the last good read decides, not whether a read failed, so it
  also holds when the background worker stopped, or nothing was ever read.
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .. import palette
from ..models import BusyTime, GoogleSync, Series
from ..solver import Kind, Problem, SeriesSpec, Stretch, Times, events_of
from . import config

TITLE = "Work calendar"
COLOR = palette.PRESS["Graphite"].color
TRUSTED = timedelta(hours=1)  # how long the plan goes by a read before it blocks your working hours
USUAL_HOURS = "Monday to Friday, 08:00–18:00"  # when no label says when you work
UNREAD = "Working hours are treated as busy until the work calendar syncs."

type Span = tuple[datetime, datetime]


def configured() -> bool:
    """(Without a key to read it with, it is a calendar that can't be read, not one that isn't there.)"""
    return bool(settings.GOOGLE_WORK_CALENDAR_ID)


def state() -> GoogleSync | None:
    return GoogleSync.objects.filter(busy=True).first()


def series() -> Series:
    """The work calendar's series, made when there is none yet: on top, in a priority row of its own."""
    with transaction.atomic():  # (one writer at a time, so there is never a second)
        found = Series.objects.filter(kind=Series.Kind.BUSY).first()
        if found is None:
            top = Series.objects.aggregate(top=Max("priority"))["top"]
            found = Series.objects.create(kind=Series.Kind.BUSY, title=TITLE, color=COLOR, priority=(top or 0) + 1)
    return found


def merged(spans: Iterable[Span]) -> list[Span]:
    """The same time as stretches that neither overlap nor touch, in order."""
    found: list[Span] = []
    for start, end in sorted(spans):
        if found and start <= found[-1][1]:
            found[-1] = found[-1][0], max(found[-1][1], end)
        elif start < end:
            found.append((start, end))
    return found


def _without(spans: Iterable[Span], taken: Iterable[Span]) -> list[Span]:
    """What is left of the time in `spans` when the time in `taken` is cut out."""
    cuts = merged(taken)
    left = []
    first = 0  # the first cut that isn't over yet: a year has many of both
    for start, end in merged(spans):
        while first < len(cuts) and cuts[first][1] <= start:
            first += 1
        cursor, n = start, first
        while n < len(cuts) and cuts[n][0] < end:
            begin, stop = cuts[n]
            if cursor < begin:
                left.append((cursor, begin))
            cursor = stop
            n += 1
        if cursor < end:
            left.append((cursor, end))
    return left


def _laid_out(problem: Problem, series: Iterable[SeriesSpec]) -> list[Span]:
    """When the events (or label times) of these series are, with your changes."""
    only = replace(problem, series=list(series), steps=(), parts=(), dependencies=())
    return [(event.start, event.end) for event in events_of(only)]


def _days_off(problem: Problem, hours: Sequence[SeriesSpec]) -> list[Span]:
    """The whole days on which you skipped the time of your working hours, and none of it is left."""
    ids = {spec.id for spec in hours}
    skipped = {(c.series_id, c.original_start) for c in problem.changes if c.moved_to is None and c.series_id in ids}
    if not skipped:
        return []
    changes = [change for change in problem.changes if change.moved_to is not None]
    off: set[date] = set()
    kept: set[date] = set()
    for event in events_of(replace(problem, series=hours, steps=(), parts=(), dependencies=(), changes=changes)):
        days = off if (event.series_id, event.key) in skipped else kept
        days.add(event.start.astimezone(problem.tz).date())
    return [
        (datetime.combine(day, time.min, problem.tz), datetime.combine(day + timedelta(days=1), time.min, problem.tz))
        for day in sorted(off - kept)
    ]


def _start_of_day(moment: datetime, problem: Problem) -> datetime:
    return datetime.combine(moment.astimezone(problem.tz).date(), time.min, problem.tz)


@dataclass(frozen=True)
class WorkCalendar:
    """What is stored of the work calendar."""

    series_id: int
    busy: tuple[Span, ...] = ()
    read_at: datetime | None = None  # the last read that worked
    error: str = ""  # why the last try failed, if it did
    hours: int | None = None  # the label that covers your working hours

    def is_overdue(self, now: datetime) -> bool:
        """What was read is too old to go by."""
        return self.read_at is None or now - self.read_at > TRUSTED

    def warning(self, now: datetime) -> str:
        """What to tell you when it can't be read ("" when all is well)."""
        times = Times(now, now, timezone.get_current_timezone())
        if self.read_at is None:
            said = "The work calendar hasn't synced yet. All working hours are treated as busy."
        elif self.is_overdue(now):
            said = (
                "The work calendar hasn't synced for over an hour. All working hours are treated as busy until "
                f"syncing resumes. The last successful sync was {times.at(self.read_at)}."
            )
        elif self.error:
            said = (
                f"The last successful sync was {times.at(self.read_at)}. "
                f"The planner will use that information until {times.until(self.read_at + TRUSTED)}."
            )
        else:
            return ""
        if self.hours is None:
            said += f" Using default working hours, {USUAL_HOURS}."
        if self.error:
            said += f" {self.error}"
        return said

    def taken(self, problem: Problem, invited: Collection[int]) -> tuple[Stretch, ...]:
        """The time it takes in this problem (which doesn't have it yet). `invited`: the series of your invitations."""
        invitations = _laid_out(problem, [spec for spec in problem.series if spec.id in invited])
        off = _days_off(problem, self._label_times(problem))
        found = [Stretch(start, end) for start, end in _without(self.busy, [*invitations, *off])]
        if self.is_overdue(problem.now):
            # not a meeting, so it only fills what is open: nothing of yours is said to overlap it
            events = _laid_out(problem, [s for s in problem.series if not s.is_chain and not s.is_label_time])
            open_hours = _without(self._working_hours(problem), [*self.busy, *events, *off])
            found += [Stretch(start, end, UNREAD) for start, end in open_hours]
        return tuple(sorted(found, key=lambda stretch: stretch.start))

    def _label_times(self, problem: Problem) -> list[SeriesSpec]:
        """The times of the label that covers your working hours."""
        return [s for s in problem.series if s.is_label_time and s.label is not None and s.label.id == self.hours]

    def _working_hours(self, problem: Problem) -> list[Span]:
        """Your working hours since the last good read: before that everything was known."""
        begin = self.read_at or _start_of_day(problem.now, problem)
        for given in (self._label_times(problem), [_usual_hours(problem)]):
            spans = [(max(start, begin), end) for start, end in _laid_out(problem, given) if end > begin]
            if any(end > problem.now for _, end in spans):
                break  # (a label whose times are all over doesn't say when you work)
        return spans


def _usual_hours(problem: Problem) -> SeriesSpec:
    long_ago = _start_of_day(problem.now - timedelta(weeks=6), problem)
    monday = long_ago - timedelta(days=long_ago.weekday())
    return SeriesSpec(
        id=0,
        title=USUAL_HOURS,
        kind=Kind.RECURRING,
        start=monday + timedelta(hours=8),
        duration_minutes=600,
        rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    )


def load(row: Series, labels_with_times: Collection[int]) -> WorkCalendar:
    """What is stored for `row`, its series. A label without times doesn't say when you work."""
    record, hours = state(), config.work_hours()
    if record is not None and record.calendar_id != settings.GOOGLE_WORK_CALENDAR_ID:
        record = None  # that was another calendar
    return WorkCalendar(
        series_id=row.pk,
        busy=tuple(BusyTime.objects.filter(series=row).values_list("start", "end")),
        read_at=record.synced_at if record is not None else None,
        error=record.error if record is not None else "",
        hours=hours if hours in labels_with_times else None,
    )
