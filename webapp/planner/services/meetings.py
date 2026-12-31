"""The meetings of your work calendar one by one, for pages. The plan only knows the time they take: stretches that neither
overlap nor touch, without your invitations and days off (`work_calendar.py`). Here each stretch becomes the meetings in it,
which may lie side by side. Pure: nothing is read."""

from collections.abc import Iterable
from dataclasses import replace

from ..models import BusyTime, Series
from .local_time import wall
from .scheduler import Occurrence
from .work_calendar import WorkCalendar


def _of(stretch: Occurrence, meeting: BusyTime) -> Occurrence:
    """What a stretch of busy time has of a meeting in it."""
    start, end = max(stretch.start, meeting.start), min(stretch.end, meeting.end)
    overlaps = tuple(
        (max(begin, start), min(stop, end), what)
        for begin, stop, what in stretch.overlaps
        if begin < end and stop > start
    )
    why = ", ".join(f"{what} {wall(begin):%H:%M}-{wall(stop):%H:%M}" for begin, stop, what in overlaps)
    return replace(
        stretch, start=start, end=end, meeting=meeting, overlaps=overlaps, why=f"overlaps {why}" if why else ""
    )


def shown(occurrences: Iterable[Occurrence], work: WorkCalendar | None) -> list[Occurrence]:
    """The same occurrences, with each meeting on its own."""
    found = []
    for occurrence in occurrences:
        inside = []
        if (
            work is not None
            and occurrence.series.kind == Series.Kind.BUSY
            and not (occurrence.assumed or occurrence.kept)
        ):
            inside = [m for m in work.meetings if m.start < occurrence.end and m.end > occurrence.start]
        found += [_of(occurrence, meeting) for meeting in inside] or [occurrence]
    return found
