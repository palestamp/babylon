"""The times of an event in Edit event: each a line that opens, with the fields of that time and what you changed of it
(`partials/event_time.html`, `static/planner/js/event-times.js`). They are part of the one form of that page: what is posted
of a time has the id of its line before its name, and all of it is saved together (`editing.save_event`)."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from django.http import QueryDict
from django.utils import timezone

from .forms import EventTimeForm, FirstTimeForm
from .models import EventTime, EventTimeRetime, EventTimeSkip, Series, SeriesRetime, Skip
from .services.editing import TimeChange
from .services.overview import event_time_said, retime_rows
from .services.scheduler import Snapshot
from .solver import counted

ADDED = "time-added"  # names the lines that were added to the page
NEW_LINE = re.compile(r"time-new-\d+")
NEW = "New time"


@dataclass
class TimeLine:
    id: str  # of the element, which a link to the time opens, and the prefix of its fields: "time-first", "time-12"
    said: str
    form: EventTimeForm
    retimes: list[tuple[int, datetime, str, bool]] = field(default_factory=list)  # from when, and whether it holds now
    skips: list[tuple[int, datetime]] = field(default_factory=list)  # the dates to come that were left out
    moved: bool = False  # a single event that isn't at the time it was given
    new: bool = False
    # what is asked for, and not saved yet
    deleted: bool = False
    restored: set[int] = field(default_factory=set)
    removed: set[int] = field(default_factory=set)

    @property
    def facts(self) -> list[str]:
        """What the line says while it is closed."""
        found = [(len(self.retimes), "changed time"), (len(self.skips), "skipped date")]
        return [counted(number, what) for number, what in found if number] + (["Moved"] if self.moved else [])

    @property
    def unsaved(self) -> bool:
        if self.new or self.deleted or self.restored or self.removed:
            return True
        return self.form.is_bound and self.form.has_changed()

    @property
    def wrong(self) -> bool:
        return self.form.is_bound and not self.form.is_valid()

    def asks(self, posted: QueryDict) -> None:
        """Take in what was posted besides the fields."""
        self.deleted = f"{self.id}-delete" in posted
        self.restored = {pk for pk, _ in self.skips if str(pk) in posted.getlist(f"{self.id}-restore")}
        self.removed = {pk for pk, *_ in self.retimes if str(pk) in posted.getlist(f"{self.id}-remove")}

    @property
    def change(self) -> TimeChange:
        return TimeChange(self.form, self.deleted, self.restored, self.removed)


def _fields(line_id: str, posted: QueryDict | None) -> QueryDict | None:
    """What was posted of the fields of a time: nothing of one to be deleted, which shows what it has."""
    return None if posted is None or f"{line_id}-delete" in posted else posted


def new_line(series: Series, line_id: str, posted: QueryDict | None = None) -> TimeLine:
    given = EventTime(series=series, duration_minutes=series.duration_minutes or 0, rrule="FREQ=WEEKLY")
    return TimeLine(line_id, NEW, EventTimeForm(posted, instance=given, prefix=line_id), new=True)


def left_out[S: (Skip, EventTimeSkip)](skips: Iterable[S], now: datetime) -> list[S]:
    """The dates still to come that were skipped."""
    coming = (skip for skip in skips if skip.moved_to is None and skip.original_start >= now)
    return sorted(coming, key=lambda skip: skip.original_start)


def _changes[R: (SeriesRetime, EventTimeRetime)](
    retimes: Iterable[R], until: datetime | None, now: datetime
) -> list[tuple[int, datetime, str, bool]]:
    rows = retime_rows(retimes, until, timezone.localdate(now))
    return [(each.pk, each.effective_from, said, current) for each, said, current in rows]


def time_lines(series: Series, snapshot: Snapshot, now: datetime, posted: QueryDict | None = None) -> list[TimeLine]:
    """The times of an event of yours, with what was posted of them; Google's are changed there."""
    if series.imported:
        return []
    skips = [skip for skip in snapshot.skips if skip.series_id == series.pk]
    first = TimeLine(
        id="time-first",
        said=event_time_said(series),
        form=FirstTimeForm(_fields("time-first", posted), instance=series, prefix="time-first"),
        retimes=_changes((each for each in snapshot.retimes if each.series_id == series.pk), series.until, now),
        skips=[(skip.pk, skip.original_start) for skip in left_out(skips, now)],
        moved=series.kind == Series.Kind.SINGLE and bool(skips),
    )
    further = (given for given in snapshot.event_times if given.series_id == series.pk)
    lines = [first, *(_further_line(given, snapshot, now, posted) for given in further)]
    if posted is not None:
        for line in lines:
            line.asks(posted)
        if series.kind == Series.Kind.RECURRING:
            lines += [new_line(series, name, posted) for name in posted.getlist(ADDED) if NEW_LINE.fullmatch(name)]
    return lines


def _further_line(given: EventTime, snapshot: Snapshot, now: datetime, posted: QueryDict | None) -> TimeLine:
    line_id = f"time-{given.pk}"
    skips = left_out((skip for skip in snapshot.event_skips if skip.time_id == given.pk), now)
    retimes = (each for each in snapshot.event_retimes if each.time_id == given.pk)
    return TimeLine(
        id=line_id,
        said=event_time_said(given),
        form=EventTimeForm(_fields(line_id, posted), instance=given, prefix=line_id),
        retimes=_changes(retimes, given.until, now),
        skips=[(skip.pk, skip.original_start) for skip in skips],
    )
