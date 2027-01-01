"""Import the events you invite the planner's Google account to (`GOOGLE_CALENDAR_ID`), read-only.

Google owns an imported series (`Series.google_event_id`): its title, time, rule and changed occurrences (`Skip`s)
are rewritten from Google on every sync, and the editing services refuse to change them; only its priority,
draining and colour are yours. A new one joins the priority row of the latest imported series (the top of a new
row when there is none).

One sync: read what changed since the last one (`GoogleSync.sync_token`; everything ending from yesterday on when
there is none or Google forgot it), read every recurring event it touches again whole (the event and all its
changed occurrences), then write everything in one transaction and re-plan. A sync that reads everything deletes the
imported series it didn't see. Failures are kept in `GoogleSync.error` for the settings page; the next sync tries
again. Writes from Google are not undoable (no `Revision`).

`sync_all` also reads when your work calendar is busy (`work_sync.py`).
"""

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from ..google import convert
from ..google.client import Client, GoogleError, SyncTokenExpired, client
from ..models import GoogleSync, Series, Skip
from . import work_sync
from .retention import cutoff, synced_cutoff
from .scheduler import replan
from .work_sync import WorkResult

logger = logging.getLogger(__name__)

FULL_SYNC_FROM = timedelta(days=1)  # a full sync reads the events that end after this long ago


@dataclass
class SyncResult:
    created: int = 0
    updated: int = 0
    deleted: int = 0
    full: bool = False
    error: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.deleted)

    def __str__(self) -> str:
        if self.error:
            return f"Google Calendar sync failed: {self.error}"
        if not self.changed:
            return "Google Calendar: nothing changed."
        return f"Google Calendar: {self.created} new, {self.updated} changed, {self.deleted} removed."


def configured() -> bool:
    return bool(settings.GOOGLE_SERVICE_ACCOUNT_FILE and settings.GOOGLE_CALENDAR_ID)


def state() -> GoogleSync | None:
    return GoogleSync.objects.filter(busy=False).first()


def service_account_email() -> str:
    """The address to share the calendar with ("" when the key can't be read)."""
    try:
        return client(settings.GOOGLE_SERVICE_ACCOUNT_FILE).email if settings.GOOGLE_SERVICE_ACCOUNT_FILE else ""
    except GoogleError:
        return ""


# --- reading


Groups = dict[str, tuple[dict[str, Any] | None, list[dict[str, Any]]]]  # event id -> (event or gone, exceptions)


def _group(items: Iterable[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Events by id, and the changed occurrences by the id of their recurring event."""
    masters: dict[str, dict[str, Any]] = {}
    exceptions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        if item.get("recurringEventId"):
            exceptions[item["recurringEventId"]].append(item)
        else:
            masters[item["id"]] = item
    return masters, exceptions


def _read_whole(api: Client, calendar: str, event_id: str, uid: str) -> tuple[dict[str, Any] | None, list[Any]]:
    """A recurring event and all its changed occurrences, as Google has them now (None: it is gone)."""
    masters, exceptions = _group(api.events(calendar, ical_uid=uid).items)
    return masters.get(event_id), exceptions.get(event_id, [])


def _gather(api: Client, calendar: str, items: list[dict[str, Any]], full: bool) -> Groups:
    masters, exceptions = _group(items)
    if full:
        return {event_id: (master, exceptions.get(event_id, [])) for event_id, master in masters.items()}
    groups: Groups = {}
    for event_id in masters.keys() | exceptions.keys():
        master = masters.get(event_id)
        if master is not None and (master.get("status") == "cancelled" or not master.get("recurrence")):
            groups[event_id] = (master, [])  # a single event, or one that is gone: no need to read it again
            continue
        uid = (master or {}).get("iCalUID") or next(
            (item["iCalUID"] for item in exceptions.get(event_id, []) if item.get("iCalUID")), ""
        )
        groups[event_id] = _read_whole(api, calendar, event_id, uid) if uid else (master, [])
    return groups


# --- writing


def _default_priority() -> int:
    latest = Series.objects.filter(google_event_id__isnull=False).order_by("-created_at", "-pk").first()
    if latest is not None:
        return latest.priority
    top = Series.objects.aggregate(top=Max("priority"))["top"]
    return (top or 0) + 1


def _apply(series: Series, imported: convert.Imported) -> bool:
    """Put Google's fields on the series; whether any changed."""
    fields: dict[str, Any] = {
        "title": imported.title,
        "description": imported.description,
        "kind": Series.Kind.RECURRING if imported.recurring else Series.Kind.SINGLE,
        "start": imported.start,
        "duration_minutes": imported.minutes,
        "rrule": imported.rrule,
        "until": imported.until,
        "google_url": imported.url,
    }
    changed = False
    for name, value in fields.items():
        if getattr(series, name) != value:
            setattr(series, name, value)
            changed = True
    return changed


def _sync_skips(series: Series, changes: Iterable[convert.Change], forgotten: datetime | None) -> bool:
    """Make the series' changed occurrences Google's (older than `forgotten` are left to retention)."""
    wanted = {
        change.original_start: change for change in changes if forgotten is None or change.original_start >= forgotten
    }
    current = {skip.original_start: skip for skip in series.skips.all()}
    stale = [
        skip.pk
        for start, skip in current.items()
        if start not in wanted
        or (skip.moved_to, skip.duration_minutes) != (wanted[start].moved_to, wanted[start].minutes)
    ]
    fresh = [
        Skip(series=series, original_start=start, moved_to=change.moved_to, duration_minutes=change.minutes)
        for start, change in wanted.items()
        if start not in current or current[start].pk in stale
    ]
    if stale:
        Skip.objects.filter(pk__in=stale).delete()
    if fresh:
        Skip.objects.bulk_create(fresh)
    return bool(stale or fresh)


def _store(groups: Groups, full: bool, now: datetime, result: SyncResult) -> None:
    tz = timezone.get_current_timezone()
    forgotten, over = cutoff(now), synced_cutoff(now)
    existing = {s.google_event_id: s for s in Series.objects.filter(google_event_id__isnull=False)}
    priority: int | None = None
    gone: list[int] = []
    for event_id, (master, exceptions) in groups.items():
        imported = convert.convert(master, exceptions, tz) if master is not None else None
        if imported is not None and convert.ended_before(imported, over):
            imported = None
        series = existing.get(event_id)
        if imported is None:
            if series is not None:
                gone.append(series.pk)
            continue
        if series is None:
            if priority is None:
                priority = _default_priority()
            series = Series(google_event_id=event_id, priority=priority)
            _apply(series, imported)
            series.save()
            _sync_skips(series, imported.changes, forgotten)
            result.created += 1
            continue
        changed = _apply(series, imported)
        if changed:
            series.save()
        if _sync_skips(series, imported.changes, forgotten) or changed:
            result.updated += 1
    if full:
        gone += [series.pk for event_id, series in existing.items() if event_id not in groups]
    if gone:
        Series.objects.filter(pk__in=gone).delete()
        result.deleted = len(set(gone))


def sync(now: datetime | None = None) -> SyncResult:
    """Bring the imported series in line with the Google calendar; re-plans when something changed."""
    if not configured():
        return SyncResult(error="Google Calendar is not configured.")
    now = now or timezone.now()
    calendar = settings.GOOGLE_CALENDAR_ID
    record = state() or GoogleSync(calendar_id=calendar)
    if record.calendar_id != calendar:
        record.calendar_id, record.sync_token = calendar, ""
    result = SyncResult(full=not record.sync_token)
    try:
        api = client(settings.GOOGLE_SERVICE_ACCOUNT_FILE)
        try:
            if result.full:
                listing = api.events(calendar, time_min=now - FULL_SYNC_FROM)
            else:
                listing = api.events(calendar, sync_token=record.sync_token)
        except SyncTokenExpired:
            result.full = True
            listing = api.events(calendar, time_min=now - FULL_SYNC_FROM)
        groups = _gather(api, calendar, listing.items, result.full)
    except GoogleError as error:
        logger.warning("Google Calendar sync failed: %s", error)
        result.error = str(error)
        record.error, record.tried_at = result.error, now
        record.save()
        return result
    with transaction.atomic():
        _store(groups, result.full, now, result)
        record.sync_token, record.synced_at, record.tried_at, record.error = listing.sync_token, now, now, ""
        record.save()
    if result.changed:
        replan()
    return result


def sync_all() -> list[SyncResult | WorkResult]:
    """Read what is set up of the two: your invitations and your work calendar. One that fails doesn't hold up the other,
    and none is read when nothing is set up."""
    invitations = sync() if configured() else None
    return [result for result in (invitations, work_sync.sync()) if result is not None]
