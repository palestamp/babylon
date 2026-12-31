"""The app on your work laptop. Your employer shares only when you are busy, but the laptop can read the calendar itself, so
a small app there (`static/planner/laptop/`) sends what your meetings are called: their titles and locations, nothing more.
It also writes the events of your projects (`work_projects.py`), and touches no others.

Google stays in charge of which meetings there are and when (`work_sync.py`): what the app reports about any other event is
dropped. The app is dumb on purpose, as you have to install every change to it by hand: what can be decided here is.

It has a key of its own, that opens nothing else: `connect` makes it, and the page shows it once, in the command that
installs the app."""

import hashlib
import re
import secrets
import shlex
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, Field

from webapp.access import can_open

from ..models import BusyTime, WorkLaptop
from . import scheduler, work_calendar, work_projects, work_sync
from .work_calendar import WorkCalendar

VERSION = 3  # of the app (`VERSION` in sync.js): raise both when installed ones have to be replaced
FILES = Path(__file__).parent.parent / "static" / "planner" / "laptop"
LONGEST = 500  # characters of a title or location
AHEAD = timedelta(days=15)  # how far the app looks from the start of today (`DAYS_AHEAD` in sync.js)
# Apple's id of an occurrence that was changed on its own: that of its series, and when it was
WRITES = 2  # the first version that can write events
REFRESHES = 3  # the first that can make Apple Calendar get the calendar from Google
REFRESH_EVERY = timedelta(minutes=5)  # by itself it does so rarely
REFRESH_SOON = timedelta(minutes=1)  # while something waits for it
FRESH = timedelta(minutes=1)  # how old the last read of Google may be when it matters; it is read no more often either
CHANGED_OCCURRENCE = re.compile(r"/RID=\d+$")


class Event(BaseModel):
    id: str = Field(min_length=1, max_length=1100)
    start: int  # seconds since 1970
    title: str = ""
    location: str = ""


class Report(BaseModel):
    """What the app sends: the meetings, or why it couldn't read them."""

    version: int = Field(ge=0, le=1_000_000)
    error: str = ""
    events: list[Event] = Field(default_factory=list, max_length=5000)
    synced: int | None = None  # when Apple Calendar last got the calendar from Google, if it says so
    refresh: str = ""  # why it can't refresh Apple Calendar
    results: list[work_projects.Done] = Field(default_factory=list, max_length=5000)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def current() -> WorkLaptop | None:
    return WorkLaptop.objects.first()


def connect(user: AbstractBaseUser) -> str:
    """A new key for the app. The one before stops working."""
    key = secrets.token_urlsafe(32)
    with transaction.atomic():
        WorkLaptop.objects.all().delete()
        WorkLaptop.objects.create(user_id=user.pk, key_hash=_hash(key))
    return key


def disconnect() -> None:
    """Forget the key, and everything the app said."""
    with transaction.atomic():
        WorkLaptop.objects.all().delete()
        BusyTime.objects.update(title="", location="")


def with_key(authorization: str) -> tuple[WorkLaptop, str] | None:
    """The laptop whose key an Authorization header has, and that key, if its person may still use the planner."""
    scheme, _, key = authorization.partition(" ")
    if scheme != "Bearer" or not key:
        return None
    laptop = WorkLaptop.objects.select_related("user").filter(key_hash=_hash(key), user__is_active=True).first()
    return (laptop, key) if laptop is not None and can_open(laptop.user, "planner") else None


def _named(events: list[Event]) -> list[BusyTime]:
    """The stored meetings that get another title or location. An event is found by its id and its start, and one that is
    alone with its id also when it has just been moved."""
    rows: dict[str, list[BusyTime]] = {}
    for row in BusyTime.objects.exclude(uid=""):
        rows.setdefault(row.uid, []).append(row)
    said: dict[str, list[Event]] = {}
    for event in events:
        said.setdefault(CHANGED_OCCURRENCE.sub("", event.id), []).append(event)
    changed = []
    for uid, same in said.items():
        stored = rows.get(uid, [])
        for event in same:
            start = datetime.fromtimestamp(event.start, UTC)
            at_start = [row for row in stored if row.start == start]
            if not at_start and len(stored) == len(same) == 1:
                at_start = stored
            new = event.title.strip()[:LONGEST], event.location.strip()[:LONGEST]
            for row in at_start:
                if new != (row.title, row.location):
                    row.title, row.location = new
                    changed.append(row)
    return changed


def store(laptop: WorkLaptop, report: Report) -> None:
    """Keep what the app says. When it couldn't read the calendar, the titles stay as they were."""
    with transaction.atomic():
        if not report.error:
            BusyTime.objects.bulk_update(_named(report.events), ["title", "location"])
        seen: dict[str, Any] = {"seen_at": timezone.now(), "version": report.version, "error": report.error[:LONGEST]}
        seen["refresh_error"] = report.refresh[:LONGEST]
        WorkLaptop.objects.filter(pk=laptop.pk).update(**seen)


def answer(laptop: WorkLaptop, report: Report) -> dict[str, Any]:
    """What the app has to do, after what it said. It asks again with the results, until there is nothing left."""
    now = timezone.now()
    asked = _write(report, now)
    if _refresh_due(laptop, report, now):
        WorkLaptop.objects.filter(pk=laptop.pk).update(refreshed_at=now)
        asked["refresh"] = True
    return asked


def _refresh_due(laptop: WorkLaptop, report: Report, now: datetime) -> bool:
    if report.version < REFRESHES or report.error or report.results:  # (it only looks at the first answer of a run)
        return False
    synced = datetime.fromtimestamp(report.synced, UTC) if report.synced is not None else None
    last = max((moment for moment in (synced, laptop.refreshed_at) if moment is not None), default=None)
    soon = not report.refresh and work_projects.needs_refresh()
    return last is None or now - last >= (REFRESH_SOON if soon else REFRESH_EVERY)


def _write(report: Report, now: datetime) -> dict[str, Any]:
    if report.version < WRITES or report.error:
        return {}
    synced = datetime.fromtimestamp(report.synced, UTC) if report.synced is not None else None
    with transaction.atomic():
        work_projects.heard(report.results, synced, now)
    if not work_projects.any_synced():
        return {}
    if not report.results:  # the first time round
        work_projects.unheard(now)
        # what was missed since anybody looked is planned again
        scheduler.current_synced(now)
    work_projects.follow(now)
    if work_projects.needs_google(now) and not _read_google(now):
        return {}  # never write by an old picture: you may just have moved something
    return work_projects.commands(now, report.results)


def _read_google(now: datetime) -> bool:
    """Is the last read of Google fresh? Reads it if not, but one that just failed is left for a later run: the app asks
    every few seconds."""
    state = work_calendar.state()
    if state is not None and state.synced_at is not None and now - state.synced_at <= FRESH:
        return True
    if state is not None and state.error and state.tried_at is not None and now - state.tried_at <= FRESH:
        return False
    read = work_sync.sync(now)
    return read is not None and not read.error


def installer(key: str, address: str) -> str:
    """The script that installs the app on a Mac: `install.sh`, with the app and its settings in it."""
    settings_of = {"ADDRESS": address, "KEY": key, "CALENDAR": settings.GOOGLE_WORK_CALENDAR_ID}
    head = "".join(f"{name}={shlex.quote(value)}\n" for name, value in settings_of.items())
    script = (FILES / "install.sh").read_text().replace("@@SYNC@@\n", (FILES / "sync.js").read_text())
    return f"#!/bin/bash\n{head}{script}"


def named(work: WorkCalendar, now: datetime) -> tuple[int, int]:
    """How many of the meetings the app looks at have a title, and how many there are."""
    until = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0) + AHEAD
    ahead = [meeting for meeting in work.meetings if meeting.end > now and meeting.start < until]
    return sum(bool(meeting.title) for meeting in ahead), len(ahead)
