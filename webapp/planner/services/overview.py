"""How every series stands: what the series page and the assistant's list of series both show."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..models import Label, LabelTime, Series, Skip, Step
from ..solver import hm
from .local_time import wall
from .scheduler import Plan, Snapshot


@dataclass
class Standing:
    """One series: its steps, when it goes on, and what is wrong with it."""

    series: Series
    steps: int = 0
    done: int = 0
    next: datetime | None = None  # the next start that takes time
    over: bool = False  # a single event that has ended: nothing more will come of it
    waiting_for: list[str] = field(default_factory=list)  # titles of the chains it waits for
    late: list[Step] = field(default_factory=list)
    unplaceable: list[Step] = field(default_factory=list)


DAY_NAMES = {"MO": "Mon", "TU": "Tue", "WE": "Wed", "TH": "Thu", "FR": "Fri", "SA": "Sat", "SU": "Sun"}


def _days(given: LabelTime) -> str:
    """Which days a rule names: "Mon, Tue", or the rule itself when it says more than days."""
    parts = dict(piece.split("=", 1) for piece in given.rrule.split(";") if "=" in piece)
    frequency, days = parts.pop("FREQ", ""), parts.pop("BYDAY", "")
    names = [DAY_NAMES.get(day, "") for day in days.split(",")] if days else []
    if parts or not all(names) or frequency not in ("DAILY", "WEEKLY"):
        return given.rrule
    if len(names) == len(DAY_NAMES) or (frequency == "DAILY" and not names):
        return "every day"
    return ", ".join(names) or f"{wall(given.start):%a}"


def times_of(given: LabelTime, now: datetime) -> str:
    """When a label's time is: "Mon, Tue 09:00-17:00" (after the latest "this and following" change that has begun)."""
    start, minutes = wall(given.start), given.duration_minutes
    if not given.repeats:
        return f"{start:%a} {start.day} {start:%b %Y, %H:%M}-{start + timedelta(minutes=minutes):%H:%M}"
    changes = [change for change in given.retimes.all() if change.effective_from <= now]
    if changes:
        latest = max(changes, key=lambda change: change.effective_from)
        start, minutes = start + timedelta(minutes=latest.shift_minutes), latest.duration_minutes
    ends = f", until {wall(given.until):%Y-%m-%d}" if given.until is not None else ""
    hours = f"{start:%H:%M}-{start + timedelta(minutes=minutes):%H:%M}"
    return f"{_days(given)} {hours if minutes < 24 * 60 else f'from {start:%H:%M} for {hm(timedelta(minutes=minutes))}'}{ends}"


@dataclass
class LabelRow:
    """A label with what it covers and the chains assigned to it."""

    label: Label
    covers: str  # of a label that is all time
    times: list[tuple[LabelTime, str]]
    chains: list[Series]


def label_rows(now: datetime) -> list[LabelRow]:
    rows = []
    for label in Label.objects.prefetch_related("outside", "times__retimes", "chains"):
        outside = ", ".join(other.name for other in label.outside.all())
        covers = f"Any time except {outside}" if outside else "Any time"
        times = [(given, times_of(given, now)) for given in label.times.all()]
        rows.append(LabelRow(label, covers if label.all_time else "", times, list(label.chains.all())))
    return rows


def deleting(label: Label) -> str:
    """What else happens when a label is deleted."""
    chains = label.chains.count()
    times = label.times.count()
    growing = ", ".join(other.name for other in label.left_out_by.all())
    said = ["All its hours will be deleted."] if times else []
    if chains:
        subject = "The project" if chains == 1 else f"The {chains} projects"
        said.append(f"{subject} using this schedule will switch to “Any time”.")
    if growing:
        said.append(f"{growing} will no longer exclude these hours.")
    return " ".join(said)


def _is_over(series: Series, change: Skip | None, now: datetime) -> bool:
    """Whether a single event has ended, at the time and length you gave it. Having no next start doesn't say so: an
    event beyond the horizon of the plan has none either."""
    if series.kind != Series.Kind.SINGLE or series.start is None:
        return False
    start = (change.moved_to if change is not None else None) or series.start
    minutes = (change.duration_minutes if change is not None else None) or series.duration_minutes or 0
    return start + timedelta(minutes=minutes) <= now


def standings(snapshot: Snapshot, plan: Plan, now: datetime) -> list[Standing]:
    """Every series, in the order of the snapshot."""
    found = {series.pk: Standing(series) for series in snapshot.series}
    changes = {skip.series_id: skip for skip in snapshot.skips}
    for series in snapshot.series:
        found[series.pk].over = _is_over(series, changes.get(series.pk), now)
    for step in snapshot.steps:
        found[step.series_id].steps += 1
        found[step.series_id].done += step.done_at is not None
    for occurrence in plan.occurrences:  # by start, so the first one seen is the next
        standing = found[occurrence.series.pk]
        if standing.next is None and occurrence.end > now and not (occurrence.done or occurrence.no_room):
            standing.next = occurrence.start
    for pk, needs in plan.waiting_for.items():
        found[pk].waiting_for = [found[need].series.title for need in needs]
    for step in plan.late:
        found[step.series_id].late.append(step)
    for step in plan.unplaceable:
        found[step.series_id].unplaceable.append(step)
    return list(found.values())


def movable_from(steps: Iterable[Step], started: set[int]) -> int:
    """The index of the first step (of a chain, in order) that may be moved or have something put in front of it: just
    after the last one with finished work. `started` holds the steps with a finished part."""
    with_work = (i for i, step in enumerate(steps) if step.done_at is not None or step.pk in started)
    return max(with_work, default=-1) + 1
