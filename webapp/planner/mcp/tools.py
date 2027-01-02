"""The planner's MCP tools: read the plan, change it as the pages do, and ask "what if" without saving.

Descriptions are read cold by the assistant in every session, so they state ids, units and formats exactly. What the
tools do is in `reading.py`, `writing.py` and `what_if.py`.
"""

from collections.abc import Callable
from contextlib import nullcontext

from django.contrib.auth.models import User
from django.db import transaction

from webapp.mcp_server.forms import ToolArguments, bind, schema
from webapp.mcp_server.registry import Args, Tool

from . import forms as arguments
from .reading import planner_free_time, planner_labels, planner_plan, planner_series, planner_steps
from .what_if import planner_what_if
from .writing import (
    planner_add_event_time,
    planner_add_label,
    planner_add_label_time,
    planner_add_series,
    planner_add_step,
    planner_move_occurrence,
    planner_move_part,
    planner_set_done,
    planner_skip_occurrence,
    planner_undo,
    planner_unpin,
    planner_update_event_time,
    planner_update_label,
    planner_update_label_time,
    planner_update_series,
    planner_update_step,
)

READ_SCOPE = "planner:read"
WRITE_SCOPE = "planner:write"

INSTRUCTIONS = (
    "Planner: the user's calendar planner. A series is a single event, a recurring event (an RFC 5545 rule) or a "
    "chain: ordered steps the planner places itself into free time, by priority (higher first), within the "
    "time of its label and its weekdays, before its deadline. Events stay at their time; chains move around them.\n"
    "The app's pages, and some messages here, call a chain a project, a part a block, a label a schedule, and a pin of a "
    "part its fixed time (unpinning: scheduling it automatically).\n"
    "Draining: an event or chain that takes energy. Both share the day's energy budget, each minute counted once, and "
    "earn rest before the next draining one; events keep their time even over the budget.\n"
    "Ids: s<n> is a series, t<n> a step of a chain, p<n> a part of a step (a step may be split into parts). "
    "An occurrence of an event is named by its series and its 'occurrence' time from planner_plan.\n"
    "A recurring event may have several times (e<n>), each with its own rule; the occurrence says which one it is of.\n"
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
    "It is read-only here: only its priority and draining can change; its time changes in Google Calendar. "
    "A series of the kind busy is the user's work calendar: only when they are busy is known, never with what, and a "
    "meeting that is also an invitation is listed once, as the invitation. A 'warning:' line says that it can't be "
    "read: tell the user, and don't take that time for free.\n"
    "Labels (l<n>) are names for time that say where chains may go: a chain with a label is planned only in the time that "
    "label covers. A label is no series: it covers the times it is given (h<n>, which take no time, cause no rest and "
    "overlap nothing) or all time except that of other labels. Labels may lie over each other. "
    "A chain without one has the label default: all time.\n"
    "Read with planner_plan (what happens when, and why), planner_series and planner_steps. Before suggesting a "
    "change, try it with planner_what_if, which saves nothing. Every change can be undone with planner_undo."
)


Handler = Callable[[arguments.Data, Args], str]  # the call's arguments, cleaned and as they came


def _tool(
    name: str,
    description: str,
    form: type[ToolArguments],
    handler: Handler,
    *,
    write: bool = False,
    destructive: bool = False,
) -> Tool:
    def run(args: Args, user: User) -> str:
        # A write reads the rows it changes under the write lock, so it never saves over a newer change.
        with transaction.atomic() if write else nullcontext():
            return handler(bind(form, args, user), args)

    return Tool(
        name=name,
        description=description,
        input_schema=schema(form),
        handler=run,
        scope=WRITE_SCOPE if write else READ_SCOPE,
        read_only=not write,
        idempotent=not write,
        destructive=destructive,
    )


def _write(name: str, description: str, form: type[ToolArguments], handler: Handler) -> Tool:
    description += " Kept for undo (planner_undo); the answer says which steps the change moved."
    return _tool(name, description, form, handler, write=True)


TOOLS: list[Tool] = [
    _tool(
        "planner_plan",
        "What happens when, day by day, as tab-separated rows by start: events and the planned parts of chain "
        "steps. Columns: day (Mon...), start, end (local 'YYYY-MM-DD HH:MM'), min, series (s<n>), kind "
        "(single, recurring, chain, busy; label: where the label in title lies, its series h<n>: it takes no time), title, step (t<n> and its place in the chain), part (p<n> and n/of), "
        "occurrence (events: the time that names this occurrence for planner_move_occurrence and "
        "planner_skip_occurrence), flags (overlaps: "
        "partly or wholly under a higher priority, keeps its time, why says where; "
        "google: imported from Google Calendar, read-only; pinned; late; no room: takes no time, why says which pin it doesn't fit before; done), why (why it is there). The footer lists steps that can't be placed or are late, "
        "with notes on what was tried.",
        arguments.RangeArguments,
        planner_plan,
    ),
    _tool(
        "planner_series",
        "Every series, highest priority first. Columns: id (s<n>), kind, title, priority (higher gets its time "
        "first), draining (energy limits apply), when (single: start and minutes; recurring: rule, first start, "
        "minutes, until, then its further times e<n>; chain: weekdays, spread), steps_done (chains: finished/all), next (next start "
        "that takes time), deadline, status (from Google Calendar, read-only; cannot place, late, waits for "
        "<chain>), label (of a chain).",
        arguments.NoArguments,
        planner_series,
    ),
    _tool(
        "planner_labels",
        "The labels: names for time that say where the chains assigned to them may go. Columns: id (l<n>), name, covers "
        "(all time except other labels, or its times h<n>), chains (s<n> assigned to it). Assign a chain with label "
        "on planner_add_series or planner_update_series.",
        arguments.NoArguments,
        planner_labels,
    ),
    _tool(
        "planner_steps",
        "The steps of one chain in order, each followed by its parts. Columns: id (t<n> a step, p<n> a part), "
        "place (step number, or step.part), title, min, state (open, done <time>), start, end (local), deadline, "
        "flags (late, no room, cannot place, pinned), why (where a part is and why; for a step, why it can't be placed), "
        "amount (a step counted in a unit of its own, e.g. '100 pages, 40 left'; a finished part: how much was done in "
        "it), description (a step's).",
        arguments.ChainArguments,
        planner_steps,
    ),
    _tool(
        "planner_free_time",
        "Free stretches between 06:00 and 24:00 that nothing takes (past time "
        "is left out). Columns: day, start, end (local), min. By default chain work counts as taken, though "
        "the planner would move it; ignore_chains=true shows the time only events hold.",
        arguments.FreeTimeArguments,
        planner_free_time,
    ),
    _tool(
        "planner_what_if",
        "Try changes without saving anything: plan with these series added (same fields as planner_add_series) "
        "and/or these series removed, and compare with the plan now. Says where each new chain step or event "
        "would go (first 5 occurrences), which existing steps would move (old -> new), which events would be "
        "overlapping one of higher priority, and how many steps are late or can't be placed before and after.",
        arguments.WhatIfArguments,
        planner_what_if,
    ),
    _write(
        "planner_add_series",
        "Add a single event, a recurring event or a chain (with its steps). Events take their time, also when "
        "they overlap another; a chain's steps are placed into free time. Says where each step went.",
        arguments.AddSeriesArguments,
        planner_add_series,
    ),
    _write(
        "planner_add_step",
        "Add a step to a chain: at the end, or right after the step 'after' (never before finished work).",
        arguments.AddStepArguments,
        planner_add_step,
    ),
    _write(
        "planner_update_step",
        "Change a step of a chain (t<n>): only the fields given change; null clears not_before or deadline. "
        "A step's deadline counts alongside its chain's: the earlier one applies. A finished step only takes a "
        "new title or description. Says where the step is planned now.",
        arguments.UpdateStepArguments,
        planner_update_step,
    ),
    _write(
        "planner_update_series",
        "Change a series (s<n>): only the fields given change (same fields as planner_add_series, but not kind "
        "or steps); null clears an optional one, e.g. a chain's deadline. Moving a single event's start drops "
        "the moves made to it by hand. A series from Google Calendar takes only priority and draining.",
        arguments.UpdateSeriesArguments,
        planner_update_series,
    ),
    _write(
        "planner_add_event_time",
        "Give a recurring event (s<n>) a further time, with its own start, length, rule and end: gym on Tue and Thu at "
        "20:00 and also on Sat at 17:00 is one event with two times, not two events. Times of one event can't overlap.",
        arguments.AddEventTimeArguments,
        planner_add_event_time,
    ),
    _write(
        "planner_update_event_time",
        "Change a further time of an event (e<n>, listed by planner_series), for all of it; only the fields given "
        "change. The event's first time changes with planner_update_series. Times are deleted in the app.",
        arguments.UpdateEventTimeArguments,
        planner_update_event_time,
    ),
    _write(
        "planner_add_label",
        "Add a label: all time except that of other labels (all_time, outside), or with a weekly time (weekdays, "
        "time_start, time_end), or neither: it then covers nothing until planner_add_label_time.",
        arguments.AddLabelArguments,
        planner_add_label,
    ),
    _write(
        "planner_update_label",
        "Change a label (l<n>): its name, or which labels an all_time one leaves out; only the fields given change. Its "
        "times change with planner_update_label_time. Labels and their times are deleted in the app.",
        arguments.UpdateLabelArguments,
        planner_update_label,
    ),
    _write(
        "planner_add_label_time",
        "Give a label (l<n>) another time: the same hours on some days of every week.",
        arguments.AddLabelTimeArguments,
        planner_add_label_time,
    ),
    _write(
        "planner_update_label_time",
        "Change the hours or days of a time of a label (h<n>), for all of it; only the fields given change. One "
        "occurrence, or this and the later ones: planner_move_occurrence, planner_skip_occurrence.",
        arguments.UpdateLabelTimeArguments,
        planner_update_label_time,
    ),
    _write(
        "planner_set_done",
        "Tick off a chain step (t<n>) or one part of it (p<n>), or open it again with done=false. Steps finish in "
        "order: the next open one is the one to tick. Finished work counts as ended when ticked. When only some of "
        "a part got done, give the part and minutes: the rest becomes work to plan again, after resume. "
        "For a step with a unit (e.g. pages) give amount instead of minutes: it counts for its share of the minutes left, may exceed the part, and all that is left "
        "finishes the step.",
        arguments.SetDoneArguments,
        planner_set_done,
    ),
    _write(
        "planner_move_part",
        "Put a part of a chain step (p<n>) at a time and pin it there: the planner leaves it until it is unpinned "
        "and plans the rest of the chain around it. It may overlap events. Pinned and finished work of a chain stays "
        "in order; unpinned work before it that no longer fits gets no time and is reported as no room. "
        "minutes changes its length (and the step's). A finished part is only corrected to when it really happened "
        "(never ending in the future): nothing is pinned, and minutes changes how much of its step is done.",
        arguments.MovePartArguments,
        planner_move_part,
    ),
    _write(
        "planner_unpin",
        "Unpin a part (p<n>): the planner places it again.",
        arguments.PartArguments,
        planner_unpin,
    ),
    _write(
        "planner_move_occurrence",
        "Move an occurrence of a single or recurring event, or of a time of a label (series s<n> or h<n> and its 'occurrence' time from "
        "planner_plan) to another start, optionally with a new length. scope (recurring only): one (default, "
        "pinned there), following (this and every later one), all; of an event with several times only those of the same time.",
        arguments.MoveOccurrenceArguments,
        planner_move_occurrence,
    ),
    _write(
        "planner_skip_occurrence",
        "Cancel one occurrence of a recurring event or of a time of a label (series s<n> or h<n> and its 'occurrence' time from planner_plan).",
        arguments.OccurrenceArguments,
        planner_skip_occurrence,
    ),
    _tool(
        "planner_undo",
        "Undo the latest planner change (made here or in the app) and say what it was.",
        arguments.NoArguments,
        planner_undo,
        write=True,
        destructive=True,
    ),
]
