"""What the planner imports from a Google Calendar event (the API's JSON). Pure: no Django, no network.

An event is imported when the calendar's owner was invited to it: not one it organizes itself, not one it
declined, not an all-day event, not a special kind (working location, out of office, focus time, birthday).
A recurring event keeps its rule; its changed occurrences (Google's "exceptions" and EXDATEs) become changes
keyed by the start the rule gives them, as `Skip.original_start` is.

The rule is expanded the way the solver does it (`solver/recurrence.py`): in the planner's wall-clock time from the
first start, so an event kept in a time zone whose daylight saving dates differ can be an hour off for a few weeks.
"""

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrulestr

logger = logging.getLogger(__name__)

Event = Mapping[str, Any]

BUSY = "Busy"  # the title of an event whose details the calendar's sharing hides


@dataclass(frozen=True)
class Change:
    """One occurrence Google changed: cancelled (`moved_to` None), or held at `moved_to` for `minutes`."""

    original_start: datetime
    moved_to: datetime | None = None
    minutes: int | None = None


@dataclass(frozen=True)
class Imported:
    google_id: str
    title: str
    description: str
    url: str
    start: datetime  # UTC
    minutes: int
    rrule: str = ""  # the rule without UNTIL and COUNT ("" for a single event)
    until: datetime | None = None  # the last start the rule allows
    changes: tuple[Change, ...] = ()

    @property
    def recurring(self) -> bool:
        return bool(self.rrule)


def _moment(value: str) -> datetime:
    """An RFC 3339 date-time from the API, in UTC."""
    return datetime.fromisoformat(value).astimezone(UTC)


def _zone(name: str | None, fallback: tzinfo) -> tzinfo:
    if not name:
        return fallback
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return fallback


def _ical_moment(value: str, zone: tzinfo) -> datetime | None:
    """An iCalendar DATE-TIME (`20261215T100000Z`, or wall-clock time in `zone`); None for a DATE."""
    if "T" not in value:
        return None
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=zone).astimezone(UTC)


def _timed(event: Event) -> bool:
    return "dateTime" in event.get("start", {}) and "dateTime" in event.get("end", {})


def _declined(event: Event) -> bool:
    return any(a.get("self") and a.get("responseStatus") == "declined" for a in event.get("attendees", ()))


def importable(event: Event) -> bool:
    """An invitation to a timed event that the calendar's owner hasn't declined."""
    return (
        event.get("status") != "cancelled"
        and event.get("eventType", "default") == "default"
        and not event.get("organizer", {}).get("self", False)
        and not _declined(event)
        and _timed(event)
        and _minutes(event) > 0
    )


def _minutes(event: Event) -> int:
    span = _moment(event["end"]["dateTime"]) - _moment(event["start"]["dateTime"])
    return round(span / timedelta(minutes=1))


def _rule(lines: Iterable[str], start: datetime, tz: tzinfo, zone: tzinfo) -> tuple[str, datetime | None]:
    """The first RRULE without UNTIL and COUNT, and the last start they allow."""
    rules = [line.removeprefix("RRULE:") for line in lines if line.startswith("RRULE:")]
    if len(rules) > 1:
        logger.info("Google event has %d rules; only the first is imported", len(rules))
    if not rules:
        return "", None
    parts = [part for part in rules[0].split(";") if part]
    kept = [part for part in parts if part.split("=", 1)[0] not in {"UNTIL", "COUNT"}]
    body = ";".join(kept)
    wall = start.astimezone(tz).replace(tzinfo=None)
    rrulestr(body, dtstart=wall)  # raises ValueError for a rule the solver couldn't expand
    until: datetime | None = None
    for part in parts:
        key, _, value = part.partition("=")
        if key == "UNTIL":
            until = _ical_moment(value, zone)
            if until is None:  # a DATE: occurrences may start until that day ends
                last_day = datetime.strptime(value, "%Y%m%d") + timedelta(days=1, seconds=-1)
                until = last_day.replace(tzinfo=zone).astimezone(UTC)
        elif key == "COUNT":
            starts = list(rrulestr(f"{body};COUNT={int(value)}", dtstart=wall))
            until = starts[-1].replace(tzinfo=tz).astimezone(UTC) if starts else start
    return body, until


def _excluded(lines: Iterable[str], zone: tzinfo) -> list[Change]:
    """EXDATE lines: occurrences the rule gives that don't happen."""
    changes = []
    for line in lines:
        name, _, values = line.partition(":")
        if name.split(";")[0] != "EXDATE":
            if name.split(";")[0] in {"RDATE", "EXRULE"}:
                logger.info("Google event has %s; it is not imported", name.split(";")[0])
            continue
        params = dict(param.split("=", 1) for param in name.split(";")[1:] if "=" in param)
        where = _zone(params.get("TZID"), zone)
        for value in values.split(","):
            try:
                moment = _ical_moment(value.strip(), where)
            except ValueError:
                logger.info("Google event has an EXDATE the planner can't read: %r", value)
                continue
            if moment is not None:
                changes.append(Change(moment))
    return changes


def _exception(item: Event, minutes: int) -> Change | None:
    """What Google's copy of one occurrence changes; None when only its text differs."""
    original_time = item.get("originalStartTime", {}).get("dateTime")
    if original_time is None:
        return None
    original = _moment(original_time)
    if item.get("status") == "cancelled" or _declined(item) or not _timed(item):
        return Change(original)
    start = _moment(item["start"]["dateTime"])
    length = _minutes(item)
    if start == original and length == minutes:
        return None
    return Change(original, start, length if length != minutes else None)


def convert(master: Event, exceptions: Iterable[Event] = (), tz: tzinfo = UTC) -> Imported | None:
    """The event as the planner imports it (`tz` is the planner's), or None when it isn't imported."""
    if not importable(master):
        return None
    start = _moment(master["start"]["dateTime"])
    minutes = _minutes(master)
    zone = _zone(master["start"].get("timeZone"), tz)
    lines = master.get("recurrence", ())
    try:
        rrule, until = _rule(lines, start, tz, zone)
    except ValueError, TypeError:
        logger.warning("Google event %s has a rule the planner can't read: %r", master.get("id"), lines)
        return None
    changes: dict[datetime, Change] = {}
    if rrule:
        changes = {change.original_start: change for change in _excluded(lines, zone)}
        for item in exceptions:
            change = _exception(item, minutes)
            if change is not None:
                changes[change.original_start] = change
    return Imported(
        google_id=master["id"],
        title=(master.get("summary") or "").strip()[:200] or BUSY,
        description=master.get("description", ""),
        url=master.get("htmlLink", ""),
        start=start,
        minutes=minutes,
        rrule=rrule,
        until=until,
        changes=tuple(sorted(changes.values(), key=lambda change: change.original_start)),
    )


def ended_before(imported: Imported, moment: datetime) -> bool:
    """Every occurrence is over by `moment` (a recurring event without an end never is)."""
    length = timedelta(minutes=imported.minutes)
    if not imported.recurring:
        return imported.start + length < moment
    return imported.until is not None and imported.until + length < moment
