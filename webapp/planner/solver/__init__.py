"""The planner's solver: puts every series on the calendar. Pure: plain values in (`Problem`), plain values out
(`Plan`), no database and no Django. `planner/services/scheduler.py` turns stored rows into a `Problem` and
stores the `Plan`.

How a plan is made (`solve`)
----------------------------

1. **Prepare** (`pipeline.prepare`): group steps and parts by owner, and which chains wait for which.
2. **Order** (`pipeline.serving_order`): higher priority first; a chain only after the chains it waits for,
   which take on its priority so they are not starved.
3. **Serve** (`pipeline.serve`): one pass over a `Board` of taken time.

   a. Fixed time goes on the board first (`reserve_fixed_time`): finished work, pinned parts and moved
      occurrences. Nothing moves it, and it never pushes anything out: it may overlap an event.
   b. Each series in order takes its time from what is left:

      * single / recurring: each occurrence (`recurrence.slots`) stays at its time and is never moved: it is
        *suppressed* ("overridden by …") when what was placed before it by priority holds all of that time,
        and *overlapping* when it holds only some (`place_occurrence`);
      * chain: steps in position order (`chain.ChainPlacer`). A finished step keeps its time; an open one
        keeps its finished, pinned and frozen parts; the rest goes to the earliest free time after the step
        before it (`search.choose`: one slot, or split parts when that finishes it sooner) inside the chain's
        weekdays and window, under the energy rules and its pace. Chains are what adjusts.

4. **Deadlines before priority** (`pipeline.meet_deadlines`): while steps are late, serve a late chain (alone,
   or with the chains it waits for) ahead of the chains in its way, and keep the first order that leaves
   fewer steps unplaceable or late. Each try is a full serve; at most `Limits.tries` of them.
5. **Explain** (`explain`): every part and occurrence carries a `why` (set while it is placed), and each
   late chain gets notes: the work it needs against the free time it has, and what the search tried.

Glossary
--------

draining
    A series under the energy economy (`Limits`): its chain steps are cut into blocks of at most
    `block`, take at most `daily` per local day, and every draining block earns rest before the next one.
rest
    `Limits.rest_for(length)` after a draining block (a long fixed event counts as one full block).
    The search sees it through `Timeline.rested()`, where draining intervals are widened by their rest.
pinned
    Put somewhere by you: a part (drag or "move to") or an occurrence you moved. It stays there until you
    unpin it, may overlap anything, and never suppresses anything. A pin never makes a step longer: a
    pinned part longer than what is left of its step is cut to fit (`chain.pinned_parts`). The work
    before it in the chain never goes after it (`chain.outline`).
no room
    Work that doesn't fit before a later pin of its chain. The order always holds, so it gets no time at all: it
    is late, takes nothing from the board, and stands right before that pin (`PartPlan.no_room`) for you to
    resolve: move or unpin the pin, place the work by hand, or tick it. What comes after it and before the
    same pin has no room either; what comes after the pin is planned as usual.
frozen
    With a freeze horizon (`Limits.freeze`), an unpinned part that is within it keeps its stored time,
    unless something now sits there. Without one, a part you haven't finished is planned from now.
suppressed
    An occurrence that takes no time because what was placed before it by priority holds all of that time.
overlapping
    An occurrence partly under something placed before it by priority (`Event.overlaps`). It keeps the rest
    of its time, so nothing else is placed there, and says where it overlaps: whether to shorten, move or
    skip it, or leave it, is yours to decide (a call in the middle of a hike may be fine).
spread / pace
    A chain with `spread` and a deadline takes at most `ceil(steps left / days left)` steps a day.
waits until
    The end of the chains a chain waits for (`dependencies`): none of its steps start before it.
late / unplaceable
    Late: placed, but ending after its deadline, or with work that has no room. Unplaceable: no time within the horizon (and so are
    the steps after it, and the chains that wait for it).
"""

from .explain import hm
from .pipeline import solve
from .problem import (
    DEFAULT_HORIZON,
    LOOKBACK,
    MAX_PARTS,
    NO_LIMITS,
    Kind,
    Limits,
    OccurrenceChange,
    PartSpec,
    Problem,
    Retime,
    SeriesSpec,
    StepSpec,
)
from .result import Event, PartPlan, Placement, Plan

__all__ = [
    "DEFAULT_HORIZON",
    "LOOKBACK",
    "MAX_PARTS",
    "NO_LIMITS",
    "Event",
    "Kind",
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
    "hm",
    "solve",
]
