"""Another time for a recurring event: one occurrence, this and the following ones, or all of them."""

from datetime import datetime, timedelta

from dateutil.rrule import rrulestr
from django.db import transaction

from ...models import Series, SeriesRetime, Skip
from ...solver import in_minutes
from ..local_time import floor_minute, on_wall, wall
from ..scheduler import replan, settle
from .common import PlannerError, check_length, local_only, overlapping
from .occurrences import find_occurrence, move_occurrence, natural_start, place_occurrence, resize_occurrence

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


def retime(series: Series, key: datetime, start: datetime, end: datetime, scope: str) -> list[str]:
    """Put one occurrence of a recurring event at `start` until `end`, and with it (scope) `one`: only this one,
    `following`: this one and every later one, `all`: every one (the earlier ones are left alone by `following`).
    What you changed one by one (skipped, moved, resized) stays. Returns the titles of what it overlaps."""
    local_only(series)
    if scope not in SCOPES:
        raise PlannerError("Change this event, this and the following ones, or all of them.")
    if scope == "one" or series.kind != Series.Kind.RECURRING:
        return place_occurrence(series, key, start, end)
    start, end = floor_minute(start), floor_minute(end)
    minutes = in_minutes(end - start)
    check_length(minutes)
    shown = find_occurrence(series, key)
    later = series.retimes.filter(effective_from__gt=key).exists()
    if start == natural_start(shown) and minutes == shown.natural_minutes and not later:
        raise PlannerError("Nothing changed.")
    delta = wall(start) - wall(key)
    if abs(delta) >= MAX_SHIFT:
        raise PlannerError("Move it by less than a week, or change the rule.")
    with transaction.atomic():
        series.skips.filter(original_start=key).delete()  # what you set by hand is replaced
        if scope == "following" and not _is_first_occurrence(series, key):
            _retime_from(series, key, in_minutes(delta), minutes)
        else:
            _retime_all(series, key, start, minutes)
        plan = settle().plan
    return overlapping(plan, start, end, exclude=series.pk)


def retime_start(series: Series, key: datetime, start: datetime, scope: str) -> list[str]:
    """Like `retime`, keeping the length the occurrence has now (a drag to another time)."""
    local_only(series)
    if scope == "one":
        return move_occurrence(series, key, start)
    shown = find_occurrence(series, key)
    return retime(series, key, start, start + (shown.end - shown.start), scope)


def retime_length(series: Series, key: datetime, minutes: int, scope: str) -> list[str]:
    """Like `retime`, keeping the start the occurrence has now (a drag of its bottom edge)."""
    local_only(series)
    if scope == "one":
        return resize_occurrence(series, key, minutes)
    shown = find_occurrence(series, key)
    return retime(series, key, shown.start, shown.start + timedelta(minutes=minutes), scope)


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
