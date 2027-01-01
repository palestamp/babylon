"""The hours of the schedules in one week, for the small map on a schedule's and a project's form (`label-map.js`)."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from ..models import Label
from .scheduler import LabelOccurrence
from .weekview import monday_of
from .windows import full_day

MIDNIGHT = 24 * 60
Stretch = tuple[int, int, int]  # the day (0: Monday), and from and to which minute of it by the clock on the wall


@dataclass
class LabelWeek:
    title: str
    hours: dict[int, list[Stretch]] = field(default_factory=dict)  # by the pk of the label


def label_week(
    times: Collection[LabelOccurrence], now: datetime, label: int | None = None, later: int = 0
) -> LabelWeek:
    """This week, or the first one to come that has hours of `label`, when this one has none; or so many weeks later."""
    this = monday = monday_of(timezone.localdate(now))
    own = [lies for lies in times if lies.label.pk == label and timezone.localdate(lies.end) >= this]
    if own and not any(_stretches(lies, this) for lies in own):
        monday = monday_of(min(timezone.localdate(lies.start) for lies in own))
    monday += timedelta(weeks=later)
    near = {this: "This week", this + timedelta(weeks=1): "Next week"}
    found = LabelWeek(near.get(monday) or f"Week of {full_day(monday)}")
    for lies in times:
        if stretches := _stretches(lies, monday):
            found.hours.setdefault(lies.label.pk, []).extend(stretches)
    return found


@dataclass(frozen=True)
class Covered:
    """What a schedule lets a project use in a week."""

    title: str
    all_time: bool  # then `stretches` are the hours it leaves out
    stretches: list[Stretch]


def covered(
    labels: Iterable[Label], times: Collection[LabelOccurrence], now: datetime, later: int = 0
) -> dict[int | None, Covered]:
    """Of each label, and of none (None): any time. In the week `label_week` picks, or so many weeks later."""
    this = label_week(times, now, later=later)
    found: dict[int | None, Covered] = {None: Covered(this.title, True, [])}
    for label in labels:
        if label.all_time:
            outside = [stretch for other in label.outside.all() for stretch in this.hours.get(other.pk, [])]
            found[label.pk] = Covered(this.title, True, outside)
        else:
            week = label_week(times, now, label.pk, later)
            found[label.pk] = Covered(week.title, False, week.hours.get(label.pk, []))
    return found


def _stretches(lies: LabelOccurrence, monday: date) -> list[Stretch]:
    """What of it falls on each day of the week."""
    start, end = (timezone.localtime(moment).replace(tzinfo=None) for moment in (lies.start, lies.end))
    found = []
    for day in range(7):
        midnight = datetime.combine(monday + timedelta(days=day), time())
        begin, finish = ((moment - midnight) // timedelta(minutes=1) for moment in (start, end))
        if max(begin, 0) < min(finish, MIDNIGHT):
            found.append((day, max(begin, 0), min(finish, MIDNIGHT)))
    return found
