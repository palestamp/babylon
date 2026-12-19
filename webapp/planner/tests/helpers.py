from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from typing import Any
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.db import transaction

from planner.models import Series, SeriesRetime, Skip, Step, StepPart
from planner.services.scheduler import DEFAULT_HORIZON, NO_LIMITS, Limits, Plan, Snapshot, current, plan_for

AMS = ZoneInfo("Europe/Amsterdam")  # the project's TIME_ZONE


def at(month: int, day: int, hour: int = 0, minute: int = 0, year: int = 2026) -> datetime:
    """A local (Amsterdam) wall-clock time. 2026-12-07 is a Monday."""
    return datetime(year, month, day, hour, minute, tzinfo=AMS)


@contextmanager
def fresh(test: TestCase, name: str) -> Iterator[None]:
    """One row of a table test: a `subTest` whose database writes are taken back, so rows don't see each other."""
    with test.subTest(name), transaction.atomic():
        yield
        transaction.set_rollback(True)


def moments(text: str) -> list[datetime]:
    """Times in December 2026, written like "7 18:00, 8 9:30" (the day, then the local time)."""
    days = (moment.split() for moment in text.split(", ") if moment)
    return [at(12, int(day), *map(int, clock.split(":"))) for day, clock in days]


def intervals(text: str) -> list[tuple[datetime, datetime]]:
    """Starts and ends in December 2026, written like "7 18:00-19:00, 8 9:00-9:30"."""
    spans = (span.split("-") for span in text.split(", ") if span)
    return [(moments(start)[0], moments(f"{start.split()[0]} {end}")[0]) for start, end in spans]


def make_work(**fields: Any) -> Series:
    """Mon-Fri 09:00-18:00 from Monday 7 December 2026, unbound."""
    values: dict[str, Any] = {
        "title": "Work",
        "kind": Series.Kind.RECURRING,
        "priority": 50,
        "start": at(12, 7, 9),
        "duration_minutes": 540,
        "rrule": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    }
    return Series.objects.create(**{**values, **fields})


def make_chain(steps: int = 3, minutes: int = 60, **fields: Any) -> Series:
    """An evening chain: any day, 18:00-22:00."""
    values: dict[str, Any] = {
        "title": "Driving theory",
        "kind": Series.Kind.CHAIN,
        "priority": 10,
        "window_start": time(18),
        "window_end": time(22),
    }
    series = Series.objects.create(**{**values, **fields})
    for position in range(1, steps + 1):
        Step.objects.create(series=series, position=position, title=f"Step {position}", duration_minutes=minutes)
    return series


def plan(
    series: Iterable[Series],
    steps: Iterable[Step],
    skips: Iterable[Skip],
    now: datetime,
    horizon: timedelta = DEFAULT_HORIZON,
    parts: Iterable[StepPart] = (),
    dependencies: Iterable[tuple[int, int]] = (),
    limits: Limits = NO_LIMITS,
    retimes: Iterable[SeriesRetime] = (),
) -> Plan:
    """Plan just these rows."""
    snapshot = Snapshot(list(series), list(steps), list(skips), list(parts), list(dependencies), list(retimes))
    return plan_for(snapshot, now, limits, horizon)


def make_plan(now: datetime) -> Plan:
    return current(now)[1]


def step_starts(series: Series) -> list[datetime | None]:
    return [step.start for step in Step.objects.filter(series=series).order_by("position")]


NOW = at(12, 7, 7)  # Monday morning, before work


class FrozenClockMixin:
    """The services re-plan from the current time, so pin it to a known Monday morning."""

    def setUp(self) -> None:
        super().setUp()  # type: ignore[misc]  # cooperative mixin over TestCase
        patcher = patch("django.utils.timezone.now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)  # type: ignore[attr-defined]
