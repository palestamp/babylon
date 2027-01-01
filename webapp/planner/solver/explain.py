"""The sentences a plan carries: why a part is where it is, and why a chain ends after its deadline. The pages and the
assistant's tools both show them, and call a chain and a pin by different names: so these use neither."""

import math
from datetime import datetime, timedelta, tzinfo

from .problem import Limits, PartSpec

MINUTE = timedelta(minutes=1)
PINNED = "this time was chosen by hand, so the planner doesn't move it"


def in_minutes(span: timedelta) -> int:
    """A length in whole minutes, to the nearest."""
    return round(span / MINUTE)


def hm(span: timedelta) -> str:
    """A length of time for people: "2 h 10 min", "3 h", "45 min"."""
    hours, rest = divmod(in_minutes(span), 60)
    return f"{hours} h {rest:02d} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


def minutes_up(span: timedelta) -> int:
    """A length in whole minutes, rounded up."""
    return math.ceil(span / MINUTE)


def clock(moment: datetime, tz: tzinfo) -> str:
    """ "Tue 8 Dec 19:30"."""
    local = moment.astimezone(tz)
    return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def no_room_before(pin: datetime, tz: tzinfo) -> str:
    """Why work has no time: it belongs before something you pinned, and doesn't fit there."""
    return f"no room before the work you fixed at {clock(pin, tz)}"


def over_block_limit(block: timedelta) -> str:
    return f"longer than the {minutes_up(block)}-minute limit for one block: allow splitting or shorten it"


def why_held(part: PartSpec, limits: Limits) -> str:
    if part.done_at is not None:
        return ""
    if part.pinned:
        return PINNED
    return f"frozen: it starts within {minutes_up(limits.freeze) // 60} h, so it keeps its time"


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
