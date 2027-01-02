"""What every kind of change needs: its refusals, and the report of what it overlaps."""

from datetime import datetime

from ...models import EventTime, LabelTime, Series
from ..scheduler import Plan

IMPORTED = "This event is synced from Google Calendar. Change it there."
LOCAL_FIELDS = {"priority", "draining", "color", "show_on_year"}  # what you may change on an imported series

MIN_LENGTH = 5  # minutes
MAX_LENGTH = 24 * 60


class PlannerError(Exception):
    """A change that is not allowed, with a message that is safe to show."""


def local_only(series: Series | EventTime | LabelTime) -> None:
    """Google owns an imported series' time and occurrences (`google_sync`): refuse to change them here."""
    if isinstance(series, Series) and series.imported:
        raise PlannerError(IMPORTED)


def check_length(minutes: int) -> None:
    if minutes < MIN_LENGTH:
        raise PlannerError(f"The duration must be at least {MIN_LENGTH} minutes.")
    if minutes > MAX_LENGTH:
        raise PlannerError("The duration can't be longer than 24 hours.")


def overlapping(plan: Plan, start: datetime, end: datetime, exclude: int) -> list[str]:
    """Titles of what a placement now overlaps at [start, end), besides its own series (both stay: you chose it)."""
    return sorted(
        {
            o.series.title
            for o in plan.occurrences
            if o.series.pk != exclude and o.takes_time and o.start < end and o.end > start
        }
    )
