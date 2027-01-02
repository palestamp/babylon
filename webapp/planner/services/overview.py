"""How every series stands: what the series page and the assistant's list of series both show."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from django.utils import timezone

from ..models import EventTime, EventTimeRetime, Label, LabelTime, LabelTimeRetime, Series, SeriesRetime, Skip, Step
from ..solver import quoted
from .local_time import wall
from .scheduler import Plan, Snapshot
from .windows import day_said, lasting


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


RULE_DAYS = {
    "MO": "Monday",
    "TU": "Tuesday",
    "WE": "Wednesday",
    "TH": "Thursday",
    "FR": "Friday",
    "SA": "Saturday",
    "SU": "Sunday",
}
DAY_NAMES = {code: name[:3] for code, name in RULE_DAYS.items()}


def _day_range(names: list[str]) -> str:
    """ "Mon–Fri", "Mon, Wed", "Mon–Wed, Sat": three days in a row or more are a range."""
    order = list(DAY_NAMES.values())
    runs: list[list[str]] = []
    for name in sorted(set(names), key=order.index):
        if runs and order.index(name) == order.index(runs[-1][-1]) + 1:
            runs[-1].append(name)
        else:
            runs.append([name])
    return ", ".join(f"{run[0]}–{run[-1]}" if len(run) > 2 else ", ".join(run) for run in runs)


def _days(given: LabelTime) -> str:
    """Which days a rule names: "Mon–Fri", or the rule itself when it says more than days."""
    parts = dict(piece.split("=", 1) for piece in given.rrule.split(";") if "=" in piece)
    frequency, days = parts.pop("FREQ", ""), parts.pop("BYDAY", "")
    names = [DAY_NAMES.get(day, "") for day in days.split(",")] if days else []
    if parts or not all(names) or frequency not in ("DAILY", "WEEKLY"):
        return given.rrule
    if len(names) == len(DAY_NAMES) or (frequency == "DAILY" and not names):
        return "Every day"
    return _day_range(names) or f"{wall(given.start):%a}"


def times_of(given: LabelTime, now: datetime) -> str:
    """When a label's time is: "Mon–Fri, 09:00–17:00" (after the latest "this and following" change that has begun)."""
    start, minutes = wall(given.start), given.duration_minutes
    if not given.repeats:
        return f"{start:%a} {start.day} {start:%b %Y, %H:%M}–{start + timedelta(minutes=minutes):%H:%M}"
    changes = [change for change in given.retimes.all() if change.effective_from <= now]
    if changes:
        latest = max(changes, key=lambda change: change.effective_from)
        start, minutes = start + timedelta(minutes=latest.shift_minutes), latest.duration_minutes
    until = wall(given.until) if given.until is not None else None
    ends = f", until {until.day} {until:%b %Y}" if until is not None else ""
    return f"{_days(given)}, {start:%H:%M}–{start + timedelta(minutes=minutes):%H:%M}{ends}"


UNITS = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}
PLACES = {"1": "first", "2": "second", "3": "third", "4": "fourth", "-1": "last"}


def repeats(series: Series | EventTime) -> str:
    """How often an event, or one of its times, repeats, in the words of its form: "Weekdays", "Mon, Wed", "Every two months on the last Friday".
    "Custom" is a rule the form can't say either."""
    if isinstance(series, Series) and series.kind != Series.Kind.RECURRING:
        return "Never"
    parts = dict(piece.split("=", 1) for piece in series.rrule.upper().split(";") if "=" in piece)
    parts.pop("WKST", None)  # where a week begins: says nothing when it repeats every week
    unit, every = parts.pop("FREQ", ""), parts.pop("INTERVAL", "1")
    days = [day for day in parts.pop("BYDAY", "").split(",") if day]
    if parts or unit not in UNITS:
        return "Custom"
    if unit == "WEEKLY" and series.start is not None and days == [list(DAY_NAMES)[wall(series.start).weekday()]]:
        days = []  # its own day, as Google writes it
    on = _repeat_days(unit, days)
    if on is None:
        return "Custom"
    if every != "1":
        often = f"Every {'two' if every == '2' else every} {UNITS[unit]}s"
        return f"{often} on {on}" if on else often
    if unit == "WEEKLY" and on:
        return {"Mon–Fri": "Weekdays", "Mon–Sun": "Daily"}.get(on, on)
    often = {"DAILY": "Daily", "WEEKLY": "Weekly", "MONTHLY": "Monthly", "YEARLY": "Yearly"}[unit]
    return f"{often} on {on}" if on else often


def _among_times(timed: Series | EventTime) -> str:
    """How often a time repeats, where the day is what tells it from the others: "Sat" rather than "Weekly"."""
    often = repeats(timed)
    return f"{wall(timed.start):%a}" if often == "Weekly" and timed.start is not None else often


def repeats_at(series: Series, further: list[EventTime]) -> str:
    """How often an event repeats, with its `further` times: "Tue, Thu; Sat"."""
    if not further:
        return repeats(series)
    return "; ".join(dict.fromkeys([_among_times(series), *map(_among_times, further)]))


def event_time_said(timed: Series | EventTime) -> str:
    """When a time of an event is, as you gave it: "Tue, Thu, 20:00–22:00, until 5 Jan 2027", or of a single event
    "Fri 8 Jan, 20:00–22:00"."""
    assert timed.start is not None and timed.duration_minutes is not None
    start = wall(timed.start)
    until = wall(timed.until) if timed.until is not None else None
    ends = f", until {until.day} {until:%b %Y}" if until is not None else ""
    often = day_said(start.date()) if isinstance(timed, Series) and not timed.rrule else _among_times(timed)
    return f"{often}, {start:%H:%M}–{start + timedelta(minutes=timed.duration_minutes):%H:%M}{ends}"


def _repeat_days(unit: str, days: list[str]) -> str | None:
    """The days a rule names, "" for none and None for what the form can't say."""
    if not days:
        return ""
    if unit == "WEEKLY" and all(day in DAY_NAMES for day in days):
        return _day_range([DAY_NAMES[day] for day in days])
    if unit == "MONTHLY" and len(days) == 1:
        place, day = PLACES.get(days[0][:-2]), RULE_DAYS.get(days[0][-2:])
        return f"the {place} {day}" if place and day else None
    return None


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


def retime_said(retime: SeriesRetime | EventTimeRetime | LabelTimeRetime) -> str:
    """A change of this and the following ones: "starts 30 minutes later, lasts 1 hour"."""
    shift = retime.shift_minutes
    starts = f"starts {lasting(abs(shift))} {'later' if shift > 0 else 'earlier'}, " if shift else ""
    return f"{starts}lasts {lasting(retime.duration_minutes)}"


def retime_rows[R: (SeriesRetime, EventTimeRetime, LabelTimeRetime)](
    retimes: Iterable[R], until: datetime | None, today: date
) -> list[tuple[R, str, bool]]:
    """The changes of a repeating time in words, and whether it is the one that holds today: the latest that has begun,
    as each replaces those before it, and none once the repeating is over."""
    rows = sorted(retimes, key=lambda each: each.effective_from)
    over = until is not None and timezone.localdate(until) < today
    begun = [] if over else [each for each in rows if timezone.localdate(each.effective_from) <= today]
    return [(each, retime_said(each), each in begun[-1:]) for each in rows]


def deleting(label: Label) -> str:
    """What else happens when a label is deleted."""
    chains = label.chains.count()
    times = label.times.count()
    growing = quoted(other.name for other in label.left_out_by.all())
    said = ["All its hours will be deleted."] if times else []
    if chains:
        subject = "The project" if chains == 1 else f"The {chains} projects"
        said.append(f"{subject} using this schedule will switch to “Any time”.")
    if growing:
        said.append(f"{growing} will no longer exclude these hours.")
    return " ".join(said)


def deleting_series(series: Series, title: str) -> str:
    """What is asked before a project or an event is deleted; what it doesn't have isn't named."""
    if series.kind == Series.Kind.RECURRING:
        return f"Delete all {quoted([title])} events? This includes past and future dates."
    said = [f"Delete {quoted([title])}?"]
    if series.kind == Series.Kind.CHAIN:
        if series.steps.exists():
            said.append("All its steps and recorded progress will be deleted.")
        if series.followers.exists():
            said.append("Projects that depend on it will no longer have to wait.")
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
