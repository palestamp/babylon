"""Changes made from the pages and by the assistant. Each one writes and then re-places everything (see
`scheduler.replan`); what isn't allowed raises a `PlannerError`.

* `series.py`: whole series;
* `steps.py`: the steps of a chain, their order and their windows;
* `parts.py`: the parts of a step you place by hand;
* `progress.py`: finishing steps and parts;
* `occurrences.py`: single occurrences of an event, skipped or put back;
* `retiming.py`: another time for one occurrence, "this and the following ones", or all of them;
* `event_times.py`: the further times of an event;
* `days.py`: a day's own daily budget;
* `labels.py`: labels and the times they cover (moved and skipped like an event's).
"""

from .common import IMPORTED, LOCAL_FIELDS, PlannerError
from .days import set_day_budget
from .event_times import delete_event_time, delete_first_time, save_event_time
from .labels import delete_label, delete_label_time, save_label, save_label_time
from .occurrences import restore_occurrence, skip_occurrence, time_at
from .parts import place_part, unpin_part
from .progress import RESUME, set_done, set_part_amount_done, set_part_done, set_part_partly_done
from .retiming import SCOPES, place_occurrence, remove_retime
from .series import add_event, delete_series, save_series
from .steps import add_step, delete_step, move_step, move_step_to, save_notes, save_step, set_window

__all__ = [
    "IMPORTED",
    "LOCAL_FIELDS",
    "PlannerError",
    "RESUME",
    "SCOPES",
    "add_event",
    "add_step",
    "delete_event_time",
    "delete_first_time",
    "delete_label",
    "delete_label_time",
    "delete_series",
    "delete_step",
    "move_step",
    "move_step_to",
    "place_occurrence",
    "place_part",
    "remove_retime",
    "restore_occurrence",
    "save_event_time",
    "save_label",
    "save_label_time",
    "save_notes",
    "save_series",
    "save_step",
    "set_day_budget",
    "set_done",
    "set_part_amount_done",
    "set_part_done",
    "set_part_partly_done",
    "set_window",
    "skip_occurrence",
    "time_at",
    "unpin_part",
]
