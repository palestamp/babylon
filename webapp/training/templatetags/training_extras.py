import math
from datetime import datetime, timedelta

from django import template
from django.utils import timezone

from ..models import Load, SessionSet
from ..services import body_map, loads

register = template.Library()


@register.inclusion_tag("training/partials/body_map_defs.html")
def body_map_defs(body: str) -> dict[str, object]:
    """The shapes of `body`'s drawing, once a page, for every map on it to place by reference."""
    return {"groups": body_map.GROUPS[body]}


register.filter("kg", loads.kg)


@register.filter
def clock(seconds: int) -> str:
    """90 → "1:30"."""
    return f"{seconds // 60}:{seconds % 60:02d}"


@register.filter
def number(count: int) -> str:
    """2131 → "2,131"."""
    return f"{count:,}"


@register.filter
def performed(done: SessionSet, load: str) -> str:
    """A done set in words, its kg meaning `load`: "20 kg per hand × 8"."""
    return loads.performed(done.reps, done.weight, load)


@register.simple_tag
def load_choices() -> list[tuple[str, str]]:
    return Load.choices


@register.filter
def minutes(span: timedelta | None) -> str:
    """A duration as "1 h 05 min" or "45 min"."""
    if span is None:
        return ""
    total = int(span.total_seconds() // 60)
    hours, rest = divmod(total, 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"


@register.filter
def sets(count: float) -> str:
    """A number of sets, halves kept: 7.5, 8; 0 as "0"."""
    return f"{count:g}" if count == int(count) else f"{count:.1f}"


@register.filter
def when(moment: datetime | None, now: datetime) -> str:
    """A moment soon after `now`, in local time: "today 21:00", "tomorrow 07:00", "Tue 07:00", "Tue 15 Dec"."""
    if moment is None:
        return ""
    local, today = timezone.localtime(moment), timezone.localtime(now).date()
    days = (local.date() - today).days
    clock = local.strftime("%H:%M")
    if days == 0:
        return f"today {clock}"
    if days == 1:
        return f"tomorrow {clock}"
    if days < 7:
        return f"{local:%a} {clock}"
    return f"{local:%a} {local.day} {local:%b}"


@register.filter
def roughly(moment: datetime | None, now: datetime) -> str:
    """A moment soon after `now` no more exactly than an estimate knows it: "this evening", "tomorrow afternoon",
    "Thursday morning"."""
    if moment is None:
        return ""
    local = timezone.localtime(moment)
    days = (local.date() - timezone.localtime(now).date()).days
    part = (
        "night" if local.hour < 5 else "morning" if local.hour < 12 else "afternoon" if local.hour < 18 else "evening"
    )
    if days == 0:
        return "tonight" if part in ("night", "evening") else f"this {part}"
    day = "tomorrow" if days == 1 else f"{local:%A}" if days < 7 else f"{local:%a} {local.day} {local:%b}"
    return f"{day} {part}"


@register.filter
def hours_until(moment: datetime | None, now: datetime) -> str:
    """How long until `moment`: "in 40 min", "in 14 h", "in 2 d 6 h"."""
    if moment is None:
        return ""
    total = max(0, math.ceil((moment - now).total_seconds() / 60))
    if total < 60:
        return f"in {total} min"
    hours = math.ceil(total / 60)
    return f"in {hours} h" if hours < 48 else f"in {hours // 24} d {hours % 24} h"


@register.filter
def days_ago(moment: datetime | None, now: datetime) -> str:
    """ "today", "yesterday", "5 days ago" (local days); empty for never."""
    if moment is None:
        return ""
    days = (timezone.localtime(now).date() - timezone.localtime(moment).date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"
