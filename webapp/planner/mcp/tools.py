"""The planner's MCP tools: read the plan, change it as the pages do, and ask "what if" without saving.

Descriptions are read cold by the assistant in every session, so they state ids, units and formats exactly. What the
tools do is in `reading.py`, `writing.py` and `what_if.py`.
"""

import typing as t
from collections.abc import Callable

from webapp.mcp_server.registry import Args, Tool

from .arguments import WEEKDAYS
from .reading import MAX_DAYS, planner_free_time, planner_plan, planner_series, planner_steps
from .what_if import planner_what_if
from .writing import (
    planner_add_series,
    planner_add_step,
    planner_move_occurrence,
    planner_move_part,
    planner_set_done,
    planner_skip_occurrence,
    planner_undo,
    planner_unpin,
    planner_update_series,
    planner_update_step,
)

READ_SCOPE = "planner:read"
WRITE_SCOPE = "planner:write"

INSTRUCTIONS = (
    "Planner: the user's calendar planner. A series is a single event, a recurring event (an RFC 5545 rule) or a "
    "chain: ordered steps the planner places itself into free time, by priority (higher first), within the "
    "chain's window and weekdays, before its deadline. Events stay at their time; chains move around them.\n"
    "Ids: s<n> is a series, t<n> a step of a chain, p<n> a part of a step (a step may be split into parts). "
    "An occurrence of an event is named by its series and its 'occurrence' time from planner_plan.\n"
    "Times are local wall-clock 'YYYY-MM-DD HH:MM' in the planner's time zone (given in each answer); a date alone "
    "means 00:00. Lengths are minutes.\n"
    "Pinned: what the user placed by hand (a moved part or occurrence). It stays until unpinned and may overlap "
    "anything. Overlaps: an event "
    "partly or wholly under one of higher priority; it keeps its time and the user decides (shorten, move, skip or leave "
    "it): point it out, never resolve it unasked. Late: it ends after its deadline, or it has no room. No room: "
    "chain work that doesn't fit before a later part the user pinned. The order of a chain always holds, so it has "
    "no time at all (the start and end given are only where it is drawn, right before the pin): point it out, "
    "the user moves or unpins the pin, places the work by hand, or ticks it.\n"
    "Google: an event imported from the user's Google Calendar (they invited the planner's Google account to it). "
    "It is read-only here: only its priority and draining can change; its time changes in Google Calendar.\n"
    "Read with planner_plan (what happens when, and why), planner_series and planner_steps. Before suggesting a "
    "change, try it with planner_what_if, which saves nothing. Every change can be undone with planner_undo."
)


ID = {"type": "string"}
MOMENT = {"type": "string", "description": "Local 'YYYY-MM-DD HH:MM' (a date alone is 00:00)."}
STEP_PROPERTIES: dict[str, t.Any] = {
    "title": {"type": "string"},
    "minutes": {"type": "integer", "description": "Length of the step, 5 to 1440."},
    "splittable": {"type": "boolean", "description": "May be cut into parts that fill several gaps (default false)."},
    "min_part_minutes": {"type": "integer", "description": "Shortest part when split (default 30)."},
    "not_before": MOMENT,
    "deadline": MOMENT,
}
SERIES_PROPERTIES: dict[str, t.Any] = {
    "title": {"type": "string"},
    "kind": {"type": "string", "enum": ["single", "recurring", "chain"]},
    "priority": {
        "type": "integer",
        "description": "Higher gets its time first (default 0); planner_series shows the others' priorities.",
    },
    "draining": {
        "type": "boolean",
        "description": "Mentally draining: the energy limits apply (block length, daily budget, rest).",
    },
    "description": {"type": "string"},
    "start": {**MOMENT, "description": "single/recurring: the (first) start, local 'YYYY-MM-DD HH:MM'."},
    "minutes": {"type": "integer", "description": "single/recurring: how long each lasts."},
    "rrule": {"type": "string", "description": "recurring: RFC 5545 rule, e.g. 'FREQ=WEEKLY;BYDAY=MO,WE'."},
    "until": {**MOMENT, "description": "recurring: the last start (default: no end)."},
    "weekdays": {
        "type": "array",
        "items": {"type": "string", "enum": WEEKDAYS},
        "description": "chain: days its steps may start (default all).",
    },
    "window_start": {"type": "string", "description": "chain: steps start no earlier than this local 'HH:MM'."},
    "window_end": {"type": "string", "description": "chain: steps end no later than this local 'HH:MM'."},
    "not_before": {**MOMENT, "description": "chain: starts no earlier than this."},
    "deadline": {**MOMENT, "description": "chain: should be finished by this."},
    "spread": {"type": "boolean", "description": "chain: pace the steps evenly up to the deadline."},
    "depends_on": {"type": "array", "items": ID, "description": "chain: chains (s<n>) to finish first."},
    "steps": {
        "type": "array",
        "items": {"type": "object", "properties": STEP_PROPERTIES, "required": ["title", "minutes"]},
        "description": "chain: its steps, in order.",
    },
}
RANGE_PROPERTIES: dict[str, t.Any] = {
    "start": {"type": "string", "description": "First day, 'YYYY-MM-DD' (default today)."},
    "days": {"type": "integer", "description": f"How many days (default 7, at most {MAX_DAYS})."},
}


def _write(
    name: str,
    description: str,
    properties: dict[str, t.Any],
    required: list[str],
    handler: Callable[[Args, t.Any], str],
) -> Tool:
    return Tool(
        name=name,
        description=description + " Kept for undo (planner_undo); the answer says which steps the change moved.",
        input_schema={"type": "object", "properties": properties, "required": required},
        handler=handler,
        scope=WRITE_SCOPE,
        read_only=False,
        idempotent=False,
    )


TOOLS: list[Tool] = [
    Tool(
        name="planner_plan",
        description=(
            "What happens when, day by day, as tab-separated rows by start: events and the planned parts of chain "
            "steps. Columns: day (Mon...), start, end (local 'YYYY-MM-DD HH:MM'), min, series (s<n>), kind "
            "(single, recurring, chain), title, step (t<n> and its place in the chain), part (p<n> and n/of), "
            "occurrence (events: the time that names this occurrence for planner_move_occurrence and "
            "planner_skip_occurrence), flags (overlaps: "
            "partly or wholly under a higher priority, keeps its time, why says where; "
            "google: imported from Google Calendar, read-only; pinned; late; no room: takes no time, why says which pin it doesn't fit before; done), why (why it is there). The footer lists steps that can't be placed or are late, "
            "with notes on what was tried."
        ),
        input_schema={"type": "object", "properties": RANGE_PROPERTIES},
        handler=planner_plan,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_series",
        description=(
            "Every series, highest priority first. Columns: id (s<n>), kind, title, priority (higher gets its time "
            "first), draining (energy limits apply), when (single: start and minutes; recurring: rule, first start, "
            "minutes, until; chain: weekdays, window, spread), steps_done (chains: finished/all), next (next start "
            "that takes time), deadline, status (from Google Calendar, read-only; cannot place, late, waits for "
            "<chain>)."
        ),
        input_schema={"type": "object", "properties": {}},
        handler=planner_series,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_steps",
        description=(
            "The steps of one chain in order, each followed by its parts. Columns: id (t<n> a step, p<n> a part), "
            "place (step number, or step.part), title, min, state (open, done <time>), start, end (local), deadline, "
            "flags (late, no room, cannot place, pinned), why (where a part is and why; for a step, why it can't be placed)."
        ),
        input_schema={
            "type": "object",
            "properties": {"series": {**ID, "description": "The chain, s<n>."}},
            "required": ["series"],
        },
        handler=planner_steps,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_free_time",
        description=(
            "Free stretches between 06:00 and 24:00 that nothing takes (past time "
            "is left out). Columns: day, start, end (local), min. By default chain work counts as taken, though "
            "the planner would move it; ignore_chains=true shows the time only events hold."
        ),
        input_schema={
            "type": "object",
            "properties": {
                **RANGE_PROPERTIES,
                "min_minutes": {"type": "integer", "description": "Shortest stretch to list (default 30)."},
                "ignore_chains": {"type": "boolean", "description": "Count only events as taken (default false)."},
            },
        },
        handler=planner_free_time,
        scope=READ_SCOPE,
    ),
    Tool(
        name="planner_what_if",
        description=(
            "Try changes without saving anything: plan with these series added (same fields as planner_add_series) "
            "and/or these series removed, and compare with the plan now. Says where each new chain step or event "
            "would go (first 5 occurrences), which existing steps would move (old -> new), which events would be "
            "overlapping one of higher priority, and how many steps are late or can't be placed before and after."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "add": {
                    "type": "array",
                    "items": {"type": "object", "properties": SERIES_PROPERTIES, "required": ["title", "kind"]},
                },
                "remove": {"type": "array", "items": ID, "description": "Series to leave out, s<n>."},
            },
        },
        handler=planner_what_if,
        scope=READ_SCOPE,
    ),
    _write(
        "planner_add_series",
        "Add a single event, a recurring event or a chain (with its steps). Events take their time, also when "
        "they overlap another; a chain's steps are placed into free time. Says where each step went.",
        SERIES_PROPERTIES,
        ["title", "kind"],
        planner_add_series,
    ),
    _write(
        "planner_add_step",
        "Add a step to a chain: at the end, or right after the step 'after' (never before finished work).",
        {
            "series": {**ID, "description": "The chain, s<n>."},
            "after": {**ID, "description": "Step t<n>."},
            **STEP_PROPERTIES,
        },
        ["series", "title", "minutes"],
        planner_add_step,
    ),
    _write(
        "planner_update_step",
        "Change a step of a chain (t<n>): only the fields given change; null clears not_before or deadline. "
        "A step's deadline counts alongside its chain's: the earlier one applies. A finished step only takes a "
        "new title or description. Says where the step is planned now.",
        {"step": {**ID, "description": "t<n>."}, **STEP_PROPERTIES, "description": {"type": "string"}},
        ["step"],
        planner_update_step,
    ),
    _write(
        "planner_update_series",
        "Change a series (s<n>): only the fields given change (same fields as planner_add_series, but not kind "
        "or steps); null clears an optional one, e.g. a chain's deadline. Moving a single event's start drops "
        "the moves made to it by hand. A series from Google Calendar takes only priority and draining.",
        {
            "series": {**ID, "description": "s<n>."},
            **{name: value for name, value in SERIES_PROPERTIES.items() if name not in ("kind", "steps")},
        },
        ["series"],
        planner_update_series,
    ),
    _write(
        "planner_set_done",
        "Tick off a chain step (t<n>) or one part of it (p<n>), or open it again with done=false. Steps finish in "
        "order: the next open one is the one to tick. Finished work counts as ended when ticked.",
        {"id": {**ID, "description": "t<n> or p<n>."}, "done": {"type": "boolean", "description": "Default true."}},
        ["id"],
        planner_set_done,
    ),
    _write(
        "planner_move_part",
        "Put a part of a chain step (p<n>) at a time and pin it there: the planner leaves it until it is unpinned "
        "and plans the rest of the chain around it. It may overlap events. Pinned and finished work of a chain stays "
        "in order; unpinned work before it that no longer fits gets no time and is reported as no room. "
        "minutes changes its length (and the step's).",
        {
            "part": {**ID, "description": "p<n>."},
            "start": MOMENT,
            "minutes": {"type": "integer", "description": "New length (default: keep it)."},
        },
        ["part", "start"],
        planner_move_part,
    ),
    _write(
        "planner_unpin",
        "Unpin a part (p<n>): the planner places it again.",
        {"part": {**ID, "description": "p<n>."}},
        ["part"],
        planner_unpin,
    ),
    _write(
        "planner_move_occurrence",
        "Move an occurrence of a single or recurring event (series s<n> and its 'occurrence' time from "
        "planner_plan) to another start, optionally with a new length. scope (recurring only): one (default, "
        "pinned there), following (this and every later one), all.",
        {
            "series": {**ID, "description": "s<n>."},
            "occurrence": MOMENT,
            "start": MOMENT,
            "minutes": {"type": "integer", "description": "New length (default: keep it)."},
            "scope": {"type": "string", "enum": ["one", "following", "all"]},
        },
        ["series", "occurrence", "start"],
        planner_move_occurrence,
    ),
    _write(
        "planner_skip_occurrence",
        "Cancel one occurrence of a recurring event (series s<n> and its 'occurrence' time from planner_plan).",
        {"series": {**ID, "description": "s<n>."}, "occurrence": MOMENT},
        ["series", "occurrence"],
        planner_skip_occurrence,
    ),
    Tool(
        name="planner_undo",
        description="Undo the latest planner change (made here or in the app) and say what it was.",
        input_schema={"type": "object", "properties": {}},
        handler=planner_undo,
        scope=WRITE_SCOPE,
        read_only=False,
        idempotent=False,
        destructive=True,
    ),
]
