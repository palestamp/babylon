"""The sentences a plan carries: why a part is where it is, and why a chain ends after its deadline. Each is a full
sentence, as the pages and the assistant's tools show it (`docs/planner-copy.md`, "Why this time?")."""

import math
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, tzinfo

from .problem import Limits, PartSpec

MINUTE = timedelta(minutes=1)
SPREAD = "Work is spread evenly until the deadline."
BALANCED = "Draining work is spread across several days."
MOVED = "This event was moved to this time."
NO_TIME_MATCHES = "No available time matches this project's schedule and restrictions."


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


def counted(number: int, one: str) -> str:
    """ "1 minute", "20 minutes"."""
    return f"{number} {one}" if number == 1 else f"{number} {one}s"


def clock(moment: datetime, tz: tzinfo) -> str:
    """ "Tue 8 Dec 19:30"."""
    local = moment.astimezone(tz)
    return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def quoted(titles: Iterable[str]) -> str:
    """ "“Theory”", "“Theory” and “Reading”"."""
    names = [f"“{title}”" for title in titles]
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]])) if names else ""


def day_name(day: date, today: date) -> str:
    """ "Tuesday", or "Tuesday 15 December" when that could be another one."""
    if 0 <= (day - today).days < 7:
        return f"{day:%A}"
    return f"{day:%A} {day.day} {day:%B}" + (f" {day.year}" if day.year != today.year else "")


class Times:
    """Moments in words, as you would say them beside a block that starts at `start`."""

    def __init__(self, now: datetime, start: datetime, tz: tzinfo) -> None:
        self.tz, self.today, self.day = tz, now.astimezone(tz).date(), start.astimezone(tz).date()

    def start(self, moment: datetime) -> str:
        """After "before": "14:00" today, else "Tuesday at 14:00", or "Tuesday" for its midnight."""
        local = moment.astimezone(self.tz)
        if local.date() == self.today and local.time() != time():
            return f"{local:%H:%M}"
        name = day_name(local.date(), self.today)
        return name if local.time() == time() else f"{name} at {local:%H:%M}"

    def at(self, moment: datetime) -> str:
        """After a verb: "at 14:00", or "on Tuesday at 14:00"."""
        local = moment.astimezone(self.tz)
        there = f"at {local:%H:%M}"
        return there if local.date() == self.day else f"on {day_name(local.date(), self.today)} {there}"

    def until(self, moment: datetime) -> str:
        """After "until": "14:00", or "14:00 on Tuesday"."""
        local = moment.astimezone(self.tz)
        there = f"{local:%H:%M}"
        return there if local.date() == self.day else f"{there} on {day_name(local.date(), self.today)}"

    def resumes(self, moment: datetime) -> str:
        """When you said you would go on: "at 14:00" today, "tomorrow", or "on Thursday at 09:00"."""
        day = moment.astimezone(self.tz).date()
        if day == self.today:
            return f"at {moment.astimezone(self.tz):%H:%M}"
        if day == self.today + timedelta(days=1):
            return "tomorrow"
        return f"on {day_name(day, self.today)} at {moment.astimezone(self.tz):%H:%M}"

    def due(self, deadline: datetime) -> str:
        """ "on Friday", a deadline at midnight being the end of the day before; or "on Friday at 14:00"."""
        local = deadline.astimezone(self.tz)
        if local.time() == time():
            return f"on {day_name(local.date() - timedelta(days=1), self.today)}"
        return f"on {day_name(local.date(), self.today)} at {local:%H:%M}"


def first_available(minutes: int) -> str:
    return f"This is the first available {minutes}-minute block."


def no_room_before(pin: datetime, times: Times) -> str:
    """Why work has no time: it belongs before something you pinned, and doesn't fit there."""
    return f"There isn't enough time before the fixed block {times.at(pin)}."


def over_block_limit(block: timedelta) -> str:
    return (
        f"This step is longer than the maximum block duration of {counted(minutes_up(block), 'minute')}. "
        "Allow splitting or shorten the step."
    )


def too_tiring(day: str, left: int, needs: int, *, exact: bool) -> str:
    """A day without the energy for a part; `exact` when the part can't be made shorter."""
    if left > 0 and exact:
        return (
            f"{day} has {counted(left, 'minute')} of energy remaining. This block requires {counted(needs, 'minute')}."
        )
    return f"{day}'s remaining energy budget is too small for this block."


def why_held(part: PartSpec, limits: Limits, now: datetime, tz: tzinfo) -> str:
    if part.done_at is not None:
        return ""
    if part.pinned:
        return f"You fixed this block at {part.start.astimezone(tz):%H:%M}."
    if part.start <= now:
        return "This block has already started, so the planner has kept its time."
    hours = minutes_up(limits.freeze) // 60
    within = "hour" if hours == 1 else f"{hours} hours"
    return f"This block starts within the next {within}, so the planner has kept its time."


def order_note(step: str, ends: datetime, times: Times) -> str:
    """A part you pinned stays even when the plan changed and the step before it now ends later."""
    return f" {step} now ends after it starts, {times.at(ends)}."


def lateness(todo: timedelta, free: timedelta) -> str:
    """Why a chain is late: the work it needs against the free time it has before its deadline."""
    if free < todo:
        return f"This project requires {hm(todo)} of work before its deadline, but only {hm(free)} is available."
    return (
        f"This project requires {hm(todo)} of work and has {hm(free)} available before its deadline, but the order of "
        "its steps, rest and limits prevent it from finishing on time."
    )
