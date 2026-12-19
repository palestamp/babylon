"""The words of the golden rules.

`golden.rules` says what a right plan is: `planner/how-it-works.md`, point by point, so that any plan can be held
against it. It may only use what is listed here, and a word is listed only if you entered it or can see it on the
calendar. How the solver got there (its queue, its searches, its reasons) has no word, so no rule can depend on it.
"""

from .world import Words

_BLOCK = {
    "start": "time",
    "end": "time",
    "length": "duration",
    "draining": "flag",
}
GOLDEN_WORDS = Words(
    {
        "label": {  # "Work", "Sleep", "free time"
            "name": "text",
            "draining": "flag",
            "intervals": "[interval]",
        },
        "interval": {  # a stretch of time with a label
            **_BLOCK,
            "label": "label",
            "asked_start": "time",  # where you put it; free time is what is left
            "asked_length": "duration",
            "dropped": "flag",  # you put it there, and the plan leaves it out
            "taken_until": "time",  # when everything that began before it has ended
        },
        "chain": {
            "label": "label",  # whose intervals it may use
            "priority": "number",
            "created": "time",
            "draining": "flag",
            "min_start": "time",
            "deadline": "time",
            "waits_for": "[chain]",  # it dependsOn these...
            "needs": "[chain]",  # ...and, through them, on these
            "waited_by": "[chain]",  # these depend on it
            "steps": "[step]",
            "parts": "[part]",
            "start": "time",  # of its first part, and the end of its last
            "end": "time",
        },
        "step": {
            "chain": "chain",
            "position": "number",
            "length": "duration",
            "left": "duration",  # what is neither finished nor placed by hand: the planner's to place
            "min_part": "duration",  # the whole step, if you don't allow it to be split
            "min_start": "time",
            "deadline": "time",
            "done": "flag",
            "late": "flag",  # marked late
            "no_place": "flag",  # marked as having no place
            "parts": "[part]",
            "earlier": "[step]",  # Step(1) to Step(N-1)
        },
        "part": {
            **_BLOCK,
            "chain": "chain",
            "step": "step",
            "interval": "interval",  # the one it starts in
            "done": "flag",
            "by_hand": "flag",  # you placed it
            "late": "flag",
            "no_place": "flag",  # it doesn't fit before something placed by hand
            "shown": "flag",  # it is on the calendar, as one block
            "earlier": "[part]",  # the parts of its chain in front of it, and behind it
            "later": "[part]",
            "others": "[part]",  # every other part within a day of it, of any chain
            "around": "[block]",  # the same, and labelled time that isn't free
        },
        "block": _BLOCK,  # a part or an interval
        "stored": {  # a part as it was before this plan was made
            "start": "time",
            "length": "duration",
            "done": "flag",
            "by_hand": "flag",
            "step": "step",
            "part": "part",  # what became of it
        },
        "limits": {
            "max_part": "duration",  # max_part_size
            "energy": "duration",  # of one day
        },
    },
    {"now": "time", "horizon": "time", "limits": "limits", "free_time": "label"},
)
