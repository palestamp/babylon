"""Another time or length for an event or a label's time: one occurrence, this and the following ones, or all of them."""

from datetime import datetime, time, timedelta

from dateutil.rrule import rrulestr
from django.db import transaction

from ...models import EventTime, EventTimeRetime, LabelTime, LabelTimeRetime, Series, SeriesRetime
from ...solver import in_minutes
from ..local_time import floor_minute, on_wall, wall
from ..scheduler import LabelOccurrence, Occurrence, Plan, replan, settle
from .common import PlannerError, check_length, local_only, overlapping
from .occurrences import Timed, change_once, check_apart, find_occurrence, natural_start, shift_changes

SCOPES = ("one", "following", "all")
MAX_SHIFT = timedelta(days=7)
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
NAMES_TIMES = {"BYHOUR", "BYMINUTE", "BYSECOND"}
NAMES_DAYS = {"BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYSETPOS"}


def _shifted_rule(rule: str, days: int, clock_changes: bool) -> str:
    """The rule with its weekdays moved `days` later; refuses a rule that names days or times another way."""
    parts = dict(piece.split("=", 1) for piece in rule.split(";") if "=" in piece)
    if clock_changes and NAMES_TIMES & parts.keys():
        raise PlannerError("The recurrence rule sets the time of day. Edit the rule, or move events individually.")
    if not days:
        return rule
    weekdays = parts["BYDAY"].split(",") if "BYDAY" in parts else []
    match parts.get("FREQ"):
        case "WEEKLY" | "DAILY":
            fixed = bool(NAMES_DAYS & parts.keys())
        case "MONTHLY" | "YEARLY":
            fixed = bool((NAMES_DAYS | {"BYDAY"}) & parts.keys())
        case _:
            fixed = False
    if fixed or any(day not in DAYS for day in weekdays):  # (such as 2MO: the second Monday)
        raise PlannerError("The recurrence rule sets specific days. Edit the rule, or move events individually.")
    if weekdays:
        parts["BYDAY"] = ",".join(DAYS[(DAYS.index(day) + days) % 7] for day in weekdays)
    return ";".join(f"{name}={value}" for name, value in parts.items())


def _is_first_occurrence(timed: Timed, key: datetime) -> bool:
    assert timed.start is not None
    rule = rrulestr(timed.rrule, dtstart=wall(timed.start))
    return rule.before(wall(key), inc=False) is None


def place_occurrence(
    timed: Timed, key: datetime, start: datetime | None = None, minutes: int | None = None, scope: str = "one"
) -> list[str]:
    """Put one occurrence of an event at `start`, make it last `minutes`, or both as one change (what isn't given stays
    as it is). Of a recurring event this changes (scope) `one`: only this one, `following`: this one and every later one,
    `all`: every one; what you changed one by one (skipped, moved, resized) stays. Returns the titles of what it
    overlaps (time of a label overlaps nothing: it takes none)."""
    local_only(timed)
    if scope not in SCOPES:
        raise PlannerError("Apply the change to this event, this and following events, or all events.")
    if isinstance(timed, Series) and timed.kind == Series.Kind.CHAIN:
        raise PlannerError("Blocks of a step are moved individually.")
    if minutes is not None:
        check_length(minutes)
    shown = find_occurrence(timed, key)
    start = shown.start if start is None else floor_minute(start)
    minutes = shown.minutes if minutes is None else minutes
    with transaction.atomic():
        if scope == "one" or not timed.rrule:
            plan = change_once(timed, shown, start, minutes)
        else:
            plan = _retime(timed, shown, start, minutes, following=scope == "following")
    if isinstance(timed, LabelTime):
        return []
    event = timed.series_id if isinstance(timed, EventTime) else timed.pk
    return overlapping(plan, start, start + timedelta(minutes=minutes), exclude=event)


def _retime(
    timed: Timed, shown: Occurrence | LabelOccurrence, start: datetime, minutes: int, *, following: bool
) -> Plan:
    """Change every occurrence, or (`following`) this one and the later ones."""
    key = shown.key
    assert key is not None
    later = timed.retimes.filter(effective_from__gt=key).exists()
    if start == natural_start(shown) and minutes == shown.natural_minutes and not later:
        raise PlannerError("Nothing changed.")
    delta = wall(start) - wall(key)
    if abs(delta) >= MAX_SHIFT:
        raise PlannerError("Move by less than a week, or edit the recurrence rule.")
    timed.skips.filter(original_start=key).delete()  # what you set by hand is replaced
    if following and not _is_first_occurrence(timed, key):
        _retime_from(timed, key, in_minutes(delta), minutes)
    else:
        _retime_all(timed, key, start, minutes)
    check_apart(timed)
    return settle().plan


def _retime_from(timed: Timed, key: datetime, shift: int, minutes: int) -> None:
    """A change for `key` and every later occurrence, in place of the changes from there on."""
    timed.retimes.filter(effective_from__gte=key).delete()
    before = timed.retimes.filter(effective_from__lt=key).order_by("effective_from").last()
    current = (before.shift_minutes, before.duration_minutes) if before else (0, timed.duration_minutes)
    if (shift, minutes) != current:
        timed.retimes.create(effective_from=key, shift_minutes=shift, duration_minutes=minutes)


def _retime_all(timed: Timed, key: datetime, start: datetime, minutes: int) -> None:
    """Rewrite the event itself; what you changed one by one moves along."""
    assert timed.start is not None
    delta = wall(start) - wall(key)
    days = (wall(start).date() - wall(key).date()).days
    timed.rrule = _shifted_rule(timed.rrule, days, clock_changes=bool(delta % timedelta(days=1)))
    timed.start = on_wall(wall(timed.start) + delta)
    if timed.until is not None:
        last = wall(timed.until)
        # (a date alone includes its whole day, whatever the time of the event)
        timed.until = on_wall(last + (timedelta(days=days) if last.time() == time.max else delta))
    timed.duration_minutes = minutes
    changed = ["rrule", "start", "until", "duration_minutes"]
    timed.save(update_fields=[*changed, "updated_at"] if isinstance(timed, Series) else changed)
    timed.retimes.all().delete()
    shift_changes(timed, delta)


def remove_retime(retime: SeriesRetime | EventTimeRetime | LabelTimeRetime) -> None:
    """Put the later occurrences back at the time the series gave them before this change."""
    if isinstance(retime, SeriesRetime):
        local_only(retime.series)
    with transaction.atomic():
        retime.delete()
        check_apart(retime.series if isinstance(retime, SeriesRetime) else retime.time)
        replan()
