from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, time, timedelta
from typing import Any
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from planner import palette, solver
from planner.models import Label, LabelTime, Series, SeriesRetime, Skip, Step, StepPart
from planner.services.scheduler import DEFAULT_HORIZON, NO_LIMITS, Limits, Plan, Snapshot, current, plan_for

PRESET = palette.OFFERED[0]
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


def hours_label(opens: time | None, closes: time | None) -> Label:
    """A label for these hours of every day (None: midnight), with its time."""
    start = datetime.combine(at(11, 1), opens or time.min, timezone.get_current_timezone())
    minutes = ((closes.hour * 60 + closes.minute) if closes else 24 * 60) - start.hour * 60 - start.minute
    label, new = Label.objects.get_or_create(name=f"{opens or time.min:%H:%M}-{closes or time.min:%H:%M}")
    if new:
        LabelTime.objects.create(label=label, start=start, duration_minutes=minutes, rrule="FREQ=DAILY")
    return label


HOURS = 1_000_000  # the labels of `hours` have ids from here on


def hours(opens: time | None = None, closes: time | None = None) -> solver.Label:
    """The same for the solver alone. `asked` adds its time to a problem."""
    first = opens.hour * 60 + opens.minute if opens else 0
    last = closes.hour * 60 + closes.minute if closes else 24 * 60
    return solver.Label(HOURS + first * 10_000 + last, f"{opens or time.min:%H:%M}-{closes or time.min:%H:%M}")


def asked(*args: Any, **fields: Any) -> solver.Problem:
    """A problem with the time of every label of `hours` in it."""
    problem = solver.Problem(*args, **fields)
    times = []
    for label in {each.label for each in problem.series if each.label is not None and each.label.id >= HOURS}:
        first, last = divmod(label.id - HOURS, 10_000)
        start = at(11, 1, *divmod(first, 60))
        time_of = solver.SeriesSpec(label.id, label.name, solver.Kind.RECURRING, start=start, rrule="FREQ=DAILY")
        times.append(replace(time_of, duration_minutes=last - first, label=label))
    return replace(problem, series=[*problem.series, *sorted(times, key=lambda each: each.id)])


def make_chain(
    steps: int = 3,
    minutes: int = 60,
    opens: time | None = time(18),
    closes: time | None = time(22),
    **fields: Any,
) -> Series:
    """An evening chain: any day, 18:00-22:00, by a label for those hours (none with neither, or with your own)."""
    if "label" not in fields and (opens or closes):
        fields["label"] = hours_label(opens, closes)
    values: dict[str, Any] = {
        "title": "Driving theory",
        "kind": Series.Kind.CHAIN,
        "priority": 10,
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
    rows = list(series)
    times = LabelTime.objects.filter(label__in=[each.label_id for each in rows if each.label_id]).select_related(
        "label"
    )
    snapshot = Snapshot(
        rows, list(steps), list(skips), list(parts), list(dependencies), list(retimes), label_times=list(times)
    )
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
