"""The planner's solver: puts every series on the calendar. Pure: plain values in (`Problem`), plain values out
(`Plan`), no database and no Django. `planner/services/scheduler.py` turns stored rows into a `Problem` and
stores the `Plan`.

How a plan is made (`solve`)
----------------------------

1. **Prepare** (`pipeline.prepare`): group steps and parts by owner, and which chains wait for which.
2. **Order** (`pipeline.serving_order`): higher priority first; a chain only after the chains it waits for,
   which take on its priority so they are not starved.
3. **Serve** (`pipeline.serve`): one pass over a `Timeline` of taken time.

   a. What you placed by hand is reserved first, whatever its priority: committed parts and moved
      occurrences (`reserve_manual`).
   b. Each series in order takes its time from what is left:

      * single / recurring: each occurrence (`recurrence.slots`) takes its time, or is *suppressed*
        ("overridden by …") when something before it holds that time (`place_occurrence`);
      * chain: steps in position order (`chain.ChainPlacer`). A finished step keeps its time; an open one
        keeps its finished and *held* parts; the rest goes to the earliest free time after the step before
        it (`search.choose`: one slot, or split parts when that finishes it sooner) inside the chain's
        weekdays and window, under the energy rules and its pace.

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
held part
    A stored part that keeps its time: *committed* (placed by hand), *under way* (it has started) or
    *frozen* (it starts within `Limits.freeze` of now).
suppressed
    An occurrence that takes no time because something of higher priority (or placed by hand) holds it.
spread / pace
    A chain with `spread` and a deadline takes at most `ceil(steps left / days left)` steps a day.
waits until
    The end of the chains a chain waits for (`dependencies`): none of its steps start before it.
late / unplaceable
    Late: placed, but ending after its deadline. Unplaceable: no time within the horizon (and so are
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
