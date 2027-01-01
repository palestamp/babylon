"""The planner's solver: puts every series on the calendar. Pure: plain values in (`Problem`), plain values out
(`Plan`), no database and no Django. `planner/services/scheduler.py` turns stored rows into a `Problem` and
stores the `Plan`.

How a plan is made (`solve`)
----------------------------

1. **Prepare** (`problem.prepare`): group steps and parts by owner, and which chains wait for which.
2. **Events** (`pipeline.place_events`): every occurrence (`recurrence.slots`) stays at its time and is never moved. It
   *overlaps* when a more important event holds some or all of its time (`place_occurrence`): that is yours to resolve.
   Chains never take the time of an event. An event that carries a label takes no time: it is where that label lies.
   The events of a *busy* series are given one by one (`SeriesSpec.times`), not by a rule.
3. **Chains** (`chains.Server`): finished work and what you pinned stay exactly as they are; the rest goes around them
   as `planner/how-it-works.md` says: deadlines, then light days, then as soon as possible. How is told in `chains.py`
   (and `layout.py`, which lays out the work of one chain);
   the time it works with (gaps, rest, the load of a day) is in `grid.py`.
4. **Write it down** (`write`): the parts of every step in order, what is late or has no place, and why each part is
   where it is.

`planner/rules` says the same document as rules, and `test_rules_fuzz` holds the plans made here against them.

Glossary
--------

label
    Says where a chain may go (`Label`): in the occurrences of the events that carry it, or in all time but that of other
    labels. Labels may overlap, and take no time. A chain without one may go anywhere.
part
    A piece of a step, done in one go. No part is longer than `Limits.block`, in any chain.
draining
    Draining events and parts share a daily budget (`Limits.daily` or `Limits.days`). Overlaps count once.
    Fixed commitments may exceed the budget. Every draining activity earns rest before the next one.
light days
    Draining work is put on the least tiring days that still meet the deadlines. A day with one smallest part is light.
    A step that is late all the same, and the steps before it, go as soon as possible instead.
rest
    `Limits.rest_for(length)` after a draining block (a long event counts as one full block). Other work may use it.
pinned
    Put somewhere by you: a part (drag or "move to") or an occurrence you moved. It keeps its time and its length until
    you unpin it, and may overlap anything. The steps before it in the chain never go after it.
no room
    Work that doesn't fit before a later pin (in its chain, or in one that waits for it). It gets no time at all: it is
    late, and stands right before that pin (`PartPlan.no_room`) for you to resolve: move or unpin the pin, place the
    work by hand, or tick it. What comes after it and before the same pin has no room either; what comes after the pin
    is planned as usual. Parts of one step have no order, so a pin doesn't hold back the rest of its own step.
frozen
    Within the freeze horizon (`Limits.freeze`), an unpinned part keeps its stored time if it still fits the limits
    and all preceding work, including prerequisites, has a fixed time. Otherwise the solver plans it from now.
spread
    A chain with `spread` and a deadline gets light days too, though its work isn't draining.
late / unplaceable
    Late: placed, but ending after its deadline, or with work that has no room. Unplaceable: no time within the horizon
    (and so are the steps after it, and the chains that wait for it).
"""

from .explain import NO_TIME_MATCHES, Times, clock, counted, day_name, hm, in_minutes, quoted
from .pipeline import events_of, solve
from .problem import (
    DEFAULT_HORIZON,
    LOOKBACK,
    NO_LIMITS,
    Kind,
    Label,
    Limits,
    OccurrenceChange,
    PartSpec,
    Problem,
    Retime,
    SeriesSpec,
    StepSpec,
    Stretch,
)
from .result import Event, PartPlan, Placement, Plan

__all__ = [
    "DEFAULT_HORIZON",
    "LOOKBACK",
    "NO_LIMITS",
    "NO_TIME_MATCHES",
    "Event",
    "Kind",
    "Label",
    "Limits",
    "OccurrenceChange",
    "PartPlan",
    "PartSpec",
    "Placement",
    "Plan",
    "Problem",
    "Retime",
    "SeriesSpec",
    "StepSpec",
    "Stretch",
    "Times",
    "clock",
    "counted",
    "day_name",
    "events_of",
    "hm",
    "in_minutes",
    "quoted",
    "solve",
]
