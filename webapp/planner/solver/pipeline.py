"""The top of the solver: events stay where you put them, then the chains get the time that is left."""

from datetime import datetime

from .chains import Server
from .explain import PINNED, in_minutes
from .problem import Inputs, OccurrenceChange, Problem, SeriesSpec, prepare
from .recurrence import Slot, is_moved, occurrence_length, slots
from .result import Event, Plan
from .timeline import Claimed
from .write import write_down


def solve(problem: Problem) -> Plan:
    """Place everything and return the plan. See the package docstring for the rules."""
    inputs = prepare(problem)
    events = place_events(inputs)
    chains = Server(inputs, events)
    chains.place()
    return write_down(chains, events)


def events_of(problem: Problem) -> list[Event]:
    """Only the events and the times of labels, for what has to be known of them before there is a plan."""
    return place_events(prepare(problem))


def place_events(inputs: Inputs) -> list[Event]:
    """Every occurrence of every single and recurring series, the more important series first."""
    claimed = Claimed(inputs.tz)
    events = []
    for series in sorted(inputs.series.values(), key=lambda s: (-s.priority, s.created_at, s.id)):
        if series.is_chain:
            continue
        for slot in slots(series, inputs.lo, inputs.hi, inputs.tz, inputs.retimes, inputs.occurrence_changes.values()):
            change = inputs.occurrence_changes.get((series.id, slot.key))
            event = place_occurrence(series, slot, change, claimed)
            if event is not None:
                events.append(event)
    return events


def place_occurrence(series: SeriesSpec, slot: Slot, change: OccurrenceChange | None, claimed: Claimed) -> Event | None:
    """One occurrence of a single or recurring series: cancelled (None), moved by you (pinned), or at its time. It always
    stays; when a more important one holds some of its time, or all of it, it reports the overlap: you decide whether to
    shorten it, move it or leave it (the planner never guesses)."""
    if change is not None and change.moved_to is None:
        return None
    moved_to = change.moved_to if change is not None and is_moved(change, slot.key) else None
    start = moved_to or slot.start
    end = start + occurrence_length(slot, change)
    overlaps: tuple[tuple[datetime, datetime, str], ...] = ()
    why = PINNED
    if series.is_label_time:  # it takes no time, so nothing is in its way
        why = PINNED if moved_to is not None else ""
    elif moved_to is None:  # what you moved claims nothing and overlaps what it likes
        taken = claimed.within(start, end)
        overlaps = tuple((begin, stop, label or "something of higher priority") for begin, stop, label in taken)
        overlapping = "; ".join(
            f"overlaps {label} {begin.astimezone(claimed.tz):%H:%M}-{stop.astimezone(claimed.tz):%H:%M}"
            for begin, stop, label in overlaps
        )
        why = overlapping or slot.why
        cursor = start
        for begin, stop, _ in taken:  # the overlap is already held
            if cursor < begin:
                claimed.add(cursor, begin, series.title)
            cursor = stop
        if cursor < end:
            claimed.add(cursor, end, series.title)
    return Event(
        series.id,
        start,
        end,
        moved_from=slot.start if moved_to is not None else None,
        key=slot.key,
        natural_minutes=in_minutes(slot.length),
        change_id=change.id if change is not None else None,
        pinned=moved_to is not None,
        why=why,
        overlaps=overlaps,
    )
