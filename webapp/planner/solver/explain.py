"""The sentences a plan carries: why a part is where it is, and why a chain ends after its deadline."""

import math
from datetime import datetime, timedelta, tzinfo

from .problem import Limits, PartSpec

PINNED = "pinned: it stays where you put it until you unpin it"


def hm(span: timedelta) -> str:
    """A length of time for people: "2 h 10 min", "3 h", "45 min"."""
    minutes = round(span.total_seconds() / 60)
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


def minutes(delta: timedelta) -> int:
    return math.ceil(delta.total_seconds() / 60)


def clock(moment: datetime, tz: tzinfo) -> str:
    """ "Tue 8 Dec 19:30"."""
    local = moment.astimezone(tz)
    return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def no_room_before(pin: datetime, tz: tzinfo) -> str:
    """Why work has no time: it belongs before something you pinned, and doesn't fit there."""
    return f"no room before what you pinned at {clock(pin, tz)}"


def over_block_limit(block: timedelta) -> str:
    return f"longer than the {minutes(block)}-minute limit for one block: allow splitting or shorten it"


def why_held(part: PartSpec, limits: Limits) -> str:
    if part.done_at is not None:
        return ""
    if part.pinned:
        return PINNED
    return f"frozen: it is within the next {minutes(limits.freeze) // 60} h, so it stays put"


def order_note(step: int, ends: datetime, tz: tzinfo) -> str:
    """A part you pinned stays even when the plan changed and the step before it now ends later."""
    return f" (step {step} now ends {clock(ends, tz)}, after it)"


def lateness(todo: timedelta, free: timedelta, deadline: datetime, tz: tzinfo) -> str:
    """Why a chain is late: the work it needs against the free time it has before its deadline."""
    due = clock(deadline, tz)
    if free < todo:
        return f"needs {hm(todo)} of work before {due} but only {hm(free)} is free ({hm(todo - free)} short)"
    return (
        f"needs {hm(todo)} before {due} and {hm(free)} is free, but the steps must follow one another with their "
        "breaks, rest and limits"
    )
