"""What every kind of change needs: its refusals, and the report of what it overlaps."""

from datetime import datetime

from ...models import Series
from ..scheduler import Plan

IMPORTED = "This event comes from Google Calendar: change it there."
LOCAL_FIELDS = {"priority", "draining", "color"}  # what you may change on an imported series
POSTPONE_HOW = "Postpone it by an hour, to tomorrow or to next week."

MIN_LENGTH = 5  # minutes
MAX_LENGTH = 24 * 60


class PlannerError(Exception):
    """A change that is not allowed, with a message that is safe to show."""


def local_only(series: Series) -> None:
    """Google owns an imported series' time and occurrences (`google_sync`): refuse to change them here."""
    if series.imported:
        raise PlannerError(IMPORTED)


def check_length(minutes: int) -> None:
    if minutes < MIN_LENGTH:
        raise PlannerError(f"An event can't be shorter than {MIN_LENGTH} minutes.")
    if minutes > MAX_LENGTH:
        raise PlannerError("An event can't be longer than a day.")


def overlapping(plan: Plan, start: datetime, end: datetime, exclude: int) -> list[str]:
    """Titles of what a placement now overlaps at [start, end), besides its own series (both stay: you chose it)."""
    return sorted(
        {
            o.series.title
            for o in plan.occurrences
            if o.series.pk != exclude and not o.no_room and o.start < end and o.end > start
        }
    )
