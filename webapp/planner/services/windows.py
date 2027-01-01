"""When a step may be worked on: its window, from its earliest start to its deadline. What you chose for the step itself is
kept apart from what its project, or a later step, asks of it: changing the one never touches the other."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from ..models import Series, Step
from ..solver import Times, counted, day_name, quoted


@dataclass(frozen=True)
class Limit:
    """A deadline, and whose it is: the step's own, a `later` step's, or the project's."""

    moment: datetime
    source: str = ""  # "" for the step's own, else "the project" or "“Review vocabulary”"
    later: bool = False  # it is a later step's

    @property
    def whose(self) -> str:
        """ "the deadline", "the project's deadline", "the deadline of “Review vocabulary”"."""
        if self.later:
            return f"the deadline of {self.source}"
        return f"{self.source}'s deadline" if self.source else "the deadline"

    @property
    def said(self) -> str:
        """What it asks of an earlier step, or of any step of the project."""
        due = due_on(self.moment)
        if self.later:
            return f"This step must be completed before {self.source}, which is due on {due}."
        return f"The project is due on {due}, so this step must be completed by then."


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
            limit = Limit(step.deadline, quoted([step.title]), later=True)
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


def date_said(moment: datetime, ends: bool = False) -> str:
    """One end of a step's dates, as short as it can be: "Fri 8 Jan", "Fri 8 Jan · 18:00". The year only when it is more
    than half a year away; a deadline (`ends`) at 23:59 is its whole day."""
    clock = timezone.localtime(moment).time()
    day = (last_day(moment) if ends else None) or timezone.localdate(moment)
    year = f" {day.year}" if abs(day - timezone.localdate()) > timedelta(days=182) else ""
    whole = not timed(moment) or (ends and (clock.hour, clock.minute) == (23, 59))
    return f"{day:%a} {day.day} {day:%b}{year}" + ("" if whole else f" · {clock:%H:%M}")


def full_day(day: date) -> str:
    """ "15 January", with the year when it is another one than now."""
    return f"{day.day} {day:%B}" + (f" {day.year}" if day.year != timezone.localdate().year else "")


def days_said(first: datetime, last: datetime) -> str:
    """ "4 January – 26 March 2027", or one day; both years when they differ."""
    begins, ends = timezone.localdate(first), timezone.localdate(last)
    until = f"{ends.day} {ends:%B %Y}"
    if begins == ends:
        return until
    return f"{begins.day} {begins:%B}{f' {begins.year}' if begins.year != ends.year else ''} – {until}"


def starts_on(moment: datetime) -> str:
    """ "15 January", or "15 January at 14:00"."""
    local = timezone.localtime(moment)
    return full_day(local.date()) + (f" at {local:%H:%M}" if timed(moment) else "")


def due_on(moment: datetime) -> str:
    """The same for a deadline: one that includes a whole day is called by that day."""
    day = last_day(moment)
    assert day is not None
    return starts_on(moment) if timed(moment) else full_day(day)


def times_now() -> Times:
    """Moments in words, as seen from now."""
    now = timezone.now()
    return Times(now, now, timezone.get_current_timezone())


def at_said(moment: datetime) -> str:
    """ "at 14:00" today, "on Tuesday at 14:00", or "on Tuesday 15 December at 14:00"."""
    return times_now().at(moment)


def on_day(moment: datetime) -> str:
    """ "Monday at 17:00", or "Monday 15 December at 17:00"."""
    local = timezone.localtime(moment)
    return f"{day_name(local.date(), timezone.localdate())} at {local:%H:%M}"


def lasting(minutes: int) -> str:
    """A length in a sentence: "45 minutes", "4 hours", "1 hour 30 minutes"."""
    hours, rest = divmod(minutes, 60)
    said = [counted(hours, "hour") if hours else "", counted(rest, "minute") if rest or not hours else ""]
    return " ".join(filter(None, said))


def hours_said(start: datetime, end: datetime) -> str:
    """ "10:00–11:30", or "23:30–00:30 next day"."""
    begins, ends = timezone.localtime(start), timezone.localtime(end)
    later = " next day" if last_day(end) != begins.date() and end > start else ""
    return f"{begins:%H:%M}–{ends:%H:%M}{later}"


def span_said(start: datetime, end: datetime) -> str:
    """ "Sat 2 Jan · 10:00–11:30"."""
    return f"{day_said(timezone.localdate(start))} · {hours_said(start, end)}"
