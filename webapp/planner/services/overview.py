"""How every series stands: what the series page and the assistant's list of series both show."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..models import Label, LabelTime, LabelTimeRetime, Series, SeriesRetime, Skip, Step
from ..solver import quoted
from .local_time import wall
from .scheduler import Plan, Snapshot
from .windows import lasting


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


REPEATS = {  # the rules the event form offers by name
    "FREQ=DAILY": "Daily",
    "FREQ=WEEKLY": "Weekly",
    "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR": "Weekdays",
    "FREQ=WEEKLY;INTERVAL=2": "Every two weeks",
    "FREQ=MONTHLY": "Monthly",
}


def repeats(series: Series) -> str:
    """How often an event repeats, in the words of its form; the days of a rule that only names those."""
    if series.kind != Series.Kind.RECURRING:
        return "Never"
    parts = dict(piece.split("=", 1) for piece in series.rrule.upper().split(";") if "=" in piece)
    days = parts.get("BYDAY", "").split(",") if "BYDAY" in parts else []
    parts.pop("WKST", None)  # where a week begins: says nothing when it repeats every week
    if parts.get("INTERVAL") == "1":
        del parts["INTERVAL"]
    weekly = parts.get("FREQ") == "WEEKLY" and not set(parts) - {"FREQ", "BYDAY", "INTERVAL"}
    if weekly and series.start is not None and days == [list(DAY_NAMES)[wall(series.start).weekday()]]:
        del parts["BYDAY"]  # its own day, as Google writes it
    elif weekly and set(days) == set(list(DAY_NAMES)[:5]):
        parts["BYDAY"] = ",".join(list(DAY_NAMES)[:5])
    wanted = ";".join(f"{name}={parts[name]}" for name in ("FREQ", "INTERVAL", "BYDAY") if name in parts)
    return REPEATS.get(wanted, "Custom") if len(parts) == wanted.count("=") else "Custom"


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


def retime_said(retime: SeriesRetime | LabelTimeRetime) -> str:
    """A change of this and the following ones: "starts 30 minutes later, lasts 1 hour"."""
    shift = retime.shift_minutes
    starts = f"starts {lasting(abs(shift))} {'later' if shift > 0 else 'earlier'}, " if shift else ""
    return f"{starts}lasts {lasting(retime.duration_minutes)}"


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
