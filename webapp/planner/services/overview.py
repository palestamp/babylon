"""How every series stands: what the series page and the assistant's list of series both show."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..models import Series, Skip, Step
from .scheduler import Plan, Snapshot


@dataclass
class Standing:
    """One series: its steps, when it goes on, and what is wrong with it."""

    series: Series
    steps: int = 0
    done: int = 0
    next: datetime | None = None  # the next start that takes time
    over: bool = False  # a single event that has ended: nothing more will come of it
    waiting_for: list[str] = field(default_factory=list)  # titles of the chains it waits for
    late: list[Step] = field(default_factory=list)
    unplaceable: list[Step] = field(default_factory=list)


def _is_over(series: Series, change: Skip | None, now: datetime) -> bool:
    """Whether a single event has ended, at the time and length you gave it. Having no next start doesn't say so: an
    event beyond the horizon of the plan has none either."""
    if series.kind != Series.Kind.SINGLE or series.start is None:
        return False
    start = (change.moved_to if change is not None else None) or series.start
    minutes = (change.duration_minutes if change is not None else None) or series.duration_minutes or 0
    return start + timedelta(minutes=minutes) <= now


def standings(snapshot: Snapshot, plan: Plan, now: datetime) -> list[Standing]:
    """Every series, in the order of the snapshot."""
    found = {series.pk: Standing(series) for series in snapshot.series}
    changes = {skip.series_id: skip for skip in snapshot.skips}
    for series in snapshot.series:
        found[series.pk].over = _is_over(series, changes.get(series.pk), now)
    for step in snapshot.steps:
        found[step.series_id].steps += 1
        found[step.series_id].done += step.done_at is not None
    for occurrence in plan.occurrences:  # by start, so the first one seen is the next
        standing = found[occurrence.series.pk]
        if standing.next is None and occurrence.end > now and not (occurrence.done or occurrence.no_room):
            standing.next = occurrence.start
    for pk, needs in plan.waiting_for.items():
        found[pk].waiting_for = [found[need].series.title for need in needs]
    for step in plan.late:
        found[step.series_id].late.append(step)
    for step in plan.unplaceable:
        found[step.series_id].unplaceable.append(step)
    return list(found.values())


def movable_from(steps: Iterable[Step], started: set[int]) -> int:
    """The index of the first step (of a chain, in order) that may be moved or have something put in front of it: just
    after the last one with finished work. `started` holds the steps with a finished part."""
    with_work = (i for i, step in enumerate(steps) if step.done_at is not None or step.pk in started)
    return max(with_work, default=-1) + 1
