"""When a step may be worked on: its window, from its earliest start to its deadline. What you chose for the step itself is
kept apart from what its project, or a later step, asks of it: changing the one never touches the other."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from ..models import Series, Step


@dataclass(frozen=True)
class Limit:
    """A deadline, and whose it is: "" for the step's own, else "the project" or "step 5"."""

    moment: datetime
    source: str = ""

    @property
    def whose(self) -> str:
        """ "the deadline", "the project's deadline", "step 5's deadline"."""
        return f"{self.source}'s deadline" if self.source else "the deadline"


def own_start(step: Step, now: datetime) -> datetime | None:
    """The earliest start you gave the step, in its form or its window (`not_before`), or by saying when to go on with it
    (`pinned_not_before`), which counts only while it lies ahead."""
    wait = step.pinned_not_before
    if wait is None or wait <= now:
        return step.not_before
    return max(wait, step.not_before or wait)


def inherited_deadlines(series: Series, ordered: Sequence[Step]) -> dict[int, Limit]:
    """What asks for each open step to be finished besides its own deadline: the project, or a later step that is due before
    that (steps are done in order, so what comes after can't wait for a later date)."""
    found: dict[int, Limit] = {}
    limit = Limit(series.deadline, "the project") if series.deadline is not None else None
    for step in reversed(ordered):
        if step.done_at is not None:
            continue
        if limit is not None:
            found[step.pk] = limit
        if step.deadline is not None and (limit is None or step.deadline <= limit.moment):
            limit = Limit(step.deadline, f"step {step.position}")
    return found


def effective_deadline(step: Step, inherited: Limit | None) -> Limit | None:
    """When the step really has to be finished: the earlier of its own deadline and the one it inherits."""
    if step.deadline is not None and (inherited is None or step.deadline <= inherited.moment):
        return Limit(step.deadline)
    return inherited


# --- in words


def last_day(moment: datetime | None) -> date | None:
    """The last day there is time on before a moment: one at midnight means the end of the day before."""
    return timezone.localdate(moment - timedelta(microseconds=1)) if moment else None


def timed(moment: datetime) -> bool:
    """Whether it has a time of its own: a start at midnight means the whole day, a deadline the whole day before."""
    return timezone.localtime(moment).time() != time()


def day_said(day: date) -> str:
    """ "Sat 2 Jan", with the year when it is another one than now."""
    year = f" {day.year}" if day.year != timezone.localdate().year else ""
    return f"{day:%a} {day.day} {day:%b}{year}"


def start_said(moment: datetime) -> str:
    """ "Sat 2 Jan · 15:00", or only the day when it begins with it."""
    local = timezone.localtime(moment)
    return f"{day_said(local.date())} · {local:%H:%M}" if timed(moment) else day_said(local.date())


def deadline_said(moment: datetime) -> str:
    """The same for a deadline: one that includes a whole day is called by that day."""
    day = last_day(moment)
    assert day is not None
    return f"{day_said(day)} · {timezone.localtime(moment):%H:%M}" if timed(moment) else day_said(day)


def span_said(start: datetime, end: datetime) -> str:
    """ "Sat 2 Jan · 10:00–11:30", or "… 23:30–00:30 next day"."""
    begins, ends = timezone.localtime(start), timezone.localtime(end)
    later = " next day" if last_day(end) != begins.date() and end > start else ""
    return f"{day_said(begins.date())} · {begins:%H:%M}–{ends:%H:%M}{later}"
