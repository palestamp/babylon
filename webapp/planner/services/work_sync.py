"""Read when your work calendar (`GOOGLE_WORK_CALENDAR_ID`) is busy, from yesterday to past the planner's horizon.

It is shared with the service account as "See only free/busy", so its events have an id and a time but no title. Every
read gets all of them, and what differs from the stored `BusyTime`s is written in one transaction: a row stays the same
one when its event moves, so it keeps the title your laptop gave it (`laptop.py`). A read that fails, also in part, changes nothing but `GoogleSync.error`; what the plan does then is told in
`work_calendar.py`. The events that stand for your projects are no meetings: they go to `work_projects.py`. Like the invitations' (`google_sync.py`), these writes are not undoable.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..google.client import GoogleError, Meeting, client
from ..models import BusyTime, GoogleSync, KeptFree, Series, WorkBlock, WorkLaptop
from . import work_calendar, work_projects
from .scheduler import DEFAULT_HORIZON, replan
from .work_calendar import Span, configured

logger = logging.getLogger(__name__)

BEHIND = timedelta(days=1)  # read from the start of the day this long ago; what ended before stays as it was
AHEAD = DEFAULT_HORIZON + timedelta(days=2)  # whole days, and more than a plan made before the next read looks ahead


@dataclass(frozen=True)
class WorkResult:
    ahead: int = 0  # meetings that are not over
    changed: bool = False
    error: str = ""

    def __str__(self) -> str:
        if self.error:
            return f"Work calendar sync failed: {self.error}"
        return f"Work calendar: {self.ahead} meetings ahead, {'updated' if self.changed else 'nothing changed'}."


def _window(now: datetime) -> Span:
    """Whole days, so that two reads on one day cut the same time off."""
    today, tz = timezone.localdate(now), timezone.get_current_timezone()
    return datetime.combine(today - BEHIND, time.min, tz), datetime.combine(today + AHEAD, time.min, tz)


def _record(calendar: str) -> GoogleSync:
    record = work_calendar.state() or GoogleSync(calendar_id=calendar, busy=True)
    if record.calendar_id != calendar:
        record.calendar_id, record.synced_at = calendar, None
    return record


def _store(found: Iterable[Meeting], begin: datetime) -> tuple[Series, bool]:
    """Make the meetings from `begin` on those found; whether any changed. What was over by then stays as it was."""
    series = work_calendar.series()
    rows = list(series.busy_times.all())
    stored = {row.google_id: row for row in rows if row.google_id}
    wanted = {meeting.id: meeting for meeting in found}
    gone = [row.pk for row in rows if row.end > begin and row.google_id not in wanted]
    new, changed = [], []
    for meeting in wanted.values():
        row = stored.get(meeting.id)
        now = {"start": meeting.start, "end": meeting.end, "uid": meeting.uid, "link": meeting.link}
        if row is None:
            new.append(BusyTime(series=series, google_id=meeting.id, **now))
        elif any(getattr(row, name) != value for name, value in now.items()):
            for name, value in now.items():
                setattr(row, name, value)
            changed.append(row)
    BusyTime.objects.filter(pk__in=gone).delete()
    BusyTime.objects.bulk_update(changed, ["start", "end", "uid", "link"])
    BusyTime.objects.bulk_create(new)
    return series, bool(gone or new or changed)


def sync(now: datetime | None = None) -> WorkResult | None:
    """Bring the busy times in line with the work calendar and re-plan when they changed (None: there is no such calendar,
    and nothing is left of one there was)."""
    if not configured():
        with transaction.atomic():
            GoogleSync.objects.filter(busy=True).delete()
            WorkLaptop.objects.all().delete()
            WorkBlock.objects.all().delete()
            KeptFree.objects.all().delete()
            left, _ = Series.objects.filter(kind=Series.Kind.BUSY).delete()
        if left:
            replan()
        return None
    now = now or timezone.now()
    calendar = settings.GOOGLE_WORK_CALENDAR_ID
    begin, end = _window(now)
    try:
        api = client(settings.GOOGLE_SERVICE_ACCOUNT_FILE)
        found = api.meetings(calendar, begin, end, timezone.get_current_timezone())
    except GoogleError as error:
        logger.warning("Work calendar sync failed: %s", error)
        with transaction.atomic():
            record = _record(calendar)
            record.error, record.tried_at = str(error), now
            record.save()
        return WorkResult(error=str(error))
    with transaction.atomic():
        record = _record(calendar)
        newer = record.synced_at is not None and record.synced_at > now  # a read that began later was quicker
        overdue = record.synced_at is None or now - record.synced_at > work_calendar.TRUSTED
        if record.synced_at is None:  # another calendar than before, or the first time: nothing of ours is in it
            WorkBlock.objects.all().delete()
        if newer:
            series, changed = work_calendar.series(), False
        else:
            series, changed = _store(work_projects.note(found, begin, now), begin)
        if not newer:
            record.synced_at, record.tried_at, record.error = now, now, ""
            record.save()
        ahead = series.busy_times.filter(end__gt=now).count()
    if changed or overdue:  # (overdue: your working hours come free again)
        replan()
    work_projects.follow(now)
    return WorkResult(ahead, changed)
