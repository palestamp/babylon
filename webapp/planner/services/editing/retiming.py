"""Another time or length for an event: one occurrence, this and the following ones, or all of them."""

from datetime import datetime, timedelta

from dateutil.rrule import rrulestr
from django.db import transaction

from ...models import Series, SeriesRetime, Skip
from ...solver import in_minutes
from ..local_time import floor_minute, on_wall, wall
from ..scheduler import Occurrence, Plan, replan, settle
from .common import PlannerError, check_length, local_only, overlapping
from .occurrences import change_once, find_occurrence, natural_start

SCOPES = ("one", "following", "all")
MAX_SHIFT = timedelta(days=7)
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
NAMES_TIMES = {"BYHOUR", "BYMINUTE", "BYSECOND"}
NAMES_DAYS = {"BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYSETPOS"}


def _shifted_rule(rule: str, days: int, clock_changes: bool) -> str:
    """The rule with its weekdays moved `days` later; refuses a rule that names days or times another way."""
    parts = dict(piece.split("=", 1) for piece in rule.split(";") if "=" in piece)
    if clock_changes and NAMES_TIMES & parts.keys():
        raise PlannerError("The rule names the time of day: change the rule, or move the events one by one.")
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
        raise PlannerError("The rule names its days: change the rule, or move the events one by one.")
    if weekdays:
        parts["BYDAY"] = ",".join(DAYS[(DAYS.index(day) + days) % 7] for day in weekdays)
    return ";".join(f"{name}={value}" for name, value in parts.items())


def _is_first_occurrence(series: Series, key: datetime) -> bool:
    assert series.start is not None
    rule = rrulestr(series.rrule, dtstart=wall(series.start))
    return rule.before(wall(key), inc=False) is None


def place_occurrence(
    series: Series, key: datetime, start: datetime | None = None, minutes: int | None = None, scope: str = "one"
) -> list[str]:
    """Put one occurrence of an event at `start`, make it last `minutes`, or both as one change (what isn't given stays
    as it is). Of a recurring event this changes (scope) `one`: only this one, `following`: this one and every later one,
    `all`: every one; what you changed one by one (skipped, moved, resized) stays. Returns the titles of what it
    overlaps."""
    local_only(series)
    if scope not in SCOPES:
        raise PlannerError("Change this event, this and the following ones, or all of them.")
    if series.kind == Series.Kind.CHAIN:
        raise PlannerError("The parts of a chain are moved one by one.")
    if minutes is not None:
        check_length(minutes)
    shown = find_occurrence(series, key)
    start = shown.start if start is None else floor_minute(start)
    minutes = shown.minutes if minutes is None else minutes
    with transaction.atomic():
        if scope == "one" or series.kind != Series.Kind.RECURRING:
            plan = change_once(shown, start, minutes)
        else:
            plan = _retime(shown, start, minutes, following=scope == "following")
    if series.is_label_time:
        return []  # it takes no time
    return overlapping(plan, start, start + timedelta(minutes=minutes), exclude=series.pk)


def _retime(shown: Occurrence, start: datetime, minutes: int, *, following: bool) -> Plan:
    """Change every occurrence, or (`following`) this one and the later ones."""
    series, key = shown.series, shown.key
    assert key is not None
    later = series.retimes.filter(effective_from__gt=key).exists()
    if start == natural_start(shown) and minutes == shown.natural_minutes and not later:
        raise PlannerError("Nothing changed.")
    delta = wall(start) - wall(key)
    if abs(delta) >= MAX_SHIFT:
        raise PlannerError("Move it by less than a week, or change the rule.")
    series.skips.filter(original_start=key).delete()  # what you set by hand is replaced
    if following and not _is_first_occurrence(series, key):
        _retime_from(series, key, in_minutes(delta), minutes)
    else:
        _retime_all(series, key, start, minutes)
    return settle().plan


def _retime_from(series: Series, key: datetime, shift: int, minutes: int) -> None:
    """A change for `key` and every later occurrence, in place of the changes from there on."""
    series.retimes.filter(effective_from__gte=key).delete()
    before = series.retimes.filter(effective_from__lt=key).order_by("effective_from").last()
    current = (before.shift_minutes, before.duration_minutes) if before else (0, series.duration_minutes)
    if (shift, minutes) != current:
        SeriesRetime.objects.create(series=series, effective_from=key, shift_minutes=shift, duration_minutes=minutes)


def _retime_all(series: Series, key: datetime, start: datetime, minutes: int) -> None:
    """Rewrite the series itself; what you changed one by one moves along."""
    assert series.start is not None
    delta = wall(start) - wall(key)
    days = (wall(start).date() - wall(key).date()).days
    series.rrule = _shifted_rule(series.rrule, days, clock_changes=bool(delta % timedelta(days=1)))
    series.start = on_wall(wall(series.start) + delta)
    if series.until is not None:
        series.until = on_wall(wall(series.until) + delta)
    series.duration_minutes = minutes
    series.save(update_fields=["rrule", "start", "until", "duration_minutes", "updated_at"])
    series.retimes.all().delete()
    kept = list(series.skips.all())
    series.skips.all().delete()  # their keys move with the series (deleted first: the new keys may collide)
    for skip in kept:
        rekeyed = on_wall(wall(skip.original_start) + delta)
        if skip.moved_to == skip.original_start:
            skip.moved_to = rekeyed
        skip.pk, skip.original_start = None, rekeyed
    Skip.objects.bulk_create(kept)


def remove_retime(retime: SeriesRetime) -> None:
    """Put the later occurrences back at the time the series gave them before this change."""
    local_only(retime.series)
    with transaction.atomic():
        retime.delete()
        replan()
