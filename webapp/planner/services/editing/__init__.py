"""Changes made from the pages and by the assistant. Each one writes and then re-places everything (see
`scheduler.replan`); what isn't allowed raises a `PlannerError`.

* `series.py`: whole series;
* `steps.py`: the steps of a chain and their order;
* `parts.py`: the parts of a step you place by hand;
* `progress.py`: finishing steps and parts;
* `occurrences.py`: single occurrences of an event;
* `retiming.py`: "this and the following ones", or all of them.
"""

from .common import IMPORTED, LOCAL_FIELDS, PlannerError
from .occurrences import (
    move_occurrence,
    place_occurrence,
    postpone_occurrence,
    resize_occurrence,
    restore_occurrence,
    skip_occurrence,
)
from .parts import place_part, resize_part, set_part_time, unpin_part
from .progress import set_done, set_part_done
from .retiming import SCOPES, remove_retime, retime, retime_length, retime_start
from .series import delete_series, save_series
from .steps import add_step, delete_step, move_step, move_step_to, postpone_step, save_step

__all__ = [
    "IMPORTED",
    "LOCAL_FIELDS",
    "SCOPES",
    "PlannerError",
    "add_step",
    "delete_series",
    "delete_step",
    "move_occurrence",
    "move_step",
    "move_step_to",
    "place_occurrence",
    "place_part",
    "postpone_occurrence",
    "postpone_step",
    "remove_retime",
    "resize_occurrence",
    "resize_part",
    "restore_occurrence",
    "retime",
    "retime_length",
    "retime_start",
    "save_series",
    "save_step",
    "set_done",
    "set_part_done",
    "set_part_time",
    "skip_occurrence",
    "unpin_part",
]
