"""The tools that change the planner. Each goes through `services/editing` like a page action, and can be undone."""

from collections.abc import Callable
from datetime import datetime

from django.utils import timezone

from webapp.mcp_server.registry import Args, ToolError

from ..models import EventTime, Label, LabelTime, Series, Step, StepPart
from ..services import editing, history, scheduler
from ..services.editing import PlannerError
from ..services.overview import event_time_said, times_of
from .forms import (
    Data,
    changed_event_time,
    changed_label,
    changed_label_time,
    changed_series,
    changed_step,
    new_event_time,
    new_label,
    new_label_time,
    new_series,
    new_step,
)
from .text import span, step_label, when

BY_ASSISTANT = " (by the assistant)"
WHICH = {"one": "this occurrence", "following": "this and the following ones", "all": "every occurrence"}


def _change(label: str, work: Callable[[], str]) -> str:
    """Run one change like a page action: kept for undo, and the steps it moved reported."""
    with history.recorded(label + BY_ASSISTANT) as change, scheduler.record_moves() as moves:
        try:
            said = work()
        except PlannerError as error:
            raise ToolError(str(error)) from None
    moved = scheduler.describe_moves(moves, shown_at_most=10)
    return "\n".join(
        filter(None, [said, moved, "planner_undo takes it back." if change.revision is not None else None])
    )


def _overlaps(titles: list[str]) -> str:
    return f" It overlaps {', '.join(titles)} there (both stay)." if titles else ""


def _placed(step: Step) -> str:
    step.refresh_from_db()
    if step.unplaceable:
        return "it can't be placed: no free time within the horizon"
    if step.start is None:
        return "it has no time: no room before later work that is pinned"
    late = " (late: after its deadline, or part of it has no room before later pinned work)" if step.late else ""
    return f"planned {span(step.start, step.end)}{late}"


def _named(step: Step) -> str:
    return f"{step.series.title} – {step_label(step)}"


def _changes(data: Data, args: Args, key: str) -> Data:
    """The fields to change: what the call gave besides the id (`key`). A null clears one, which only `args`, the call as
    it came, can tell from a field left out."""
    for name in ("kind", "steps"):
        if name in args:
            raise ToolError(f'"{name}" cannot be changed here.')
    changes = {name: value for name, value in data.items() if name in args and name != key}
    if not changes:
        raise ToolError("Give at least one field to change (null clears an optional one).")
    return changes


def planner_add_series(data: Data, _args: Args) -> str:
    form, step_forms = new_series(data)

    def work() -> str:
        series = editing.save_series(form)
        steps = [editing.add_step(series, step) for step in step_forms]
        lines = [f"Added s{series.pk} {series.title} ({series.kind})."]
        lines.extend(f"t{step.pk} {step_label(step)}: {_placed(step)}" for step in steps)
        return "\n".join(lines)

    return _change(f"added {form.cleaned_data['title']}", work)


def planner_add_step(data: Data, _args: Args) -> str:
    series: Series = data["series"]
    after = data["after"] and data["after"].pk
    form = new_step(data)

    def work() -> str:
        step = editing.add_step(series, form, after=after)
        return f"Added t{step.pk} {step_label(step)} to s{series.pk} {series.title}: {_placed(step)}."

    return _change(f"added a step to {series.title}", work)


def planner_update_step(data: Data, args: Args) -> str:
    step: Step = data["step"]
    changes, title = _changes(data, args, "step"), step.title
    if step.done_at is not None and set(changes) - {"title", "description"}:
        raise ToolError(f"t{step.pk} is finished: only its title and description can change.")
    form = changed_step(step, changes)

    def work() -> str:
        saved = editing.save_step(form)
        deadline = f", by {when(saved.deadline)}" if saved.deadline else ", no deadline of its own"
        return f"Changed t{saved.pk} {_named(saved)}{deadline}: {_placed(saved)}."

    return _change(f"edited {title}", work)


def planner_update_series(data: Data, args: Args) -> str:
    series: Series = data["series"]
    changes, title = _changes(data, args, "series"), series.title
    if series.imported:
        other = set(changes) - {"priority", "draining"}
        if other:
            raise ToolError(
                f"s{series.pk} comes from Google Calendar: only its priority and draining can change here "
                f"(not {', '.join(sorted(other))})."
            )
    form = changed_series(series, changes)

    def work() -> str:
        saved = editing.save_series(form)
        return f"Changed {', '.join(sorted(changes))} of s{saved.pk} {saved.title}."

    return _change(f"edited {title}", work)


def planner_add_event_time(data: Data, _args: Args) -> str:
    series: Series = data["series"]
    form = new_event_time(series, data)

    def work() -> str:
        given = editing.save_event_time(form)
        return f"Added e{given.pk} to s{series.pk} {series.title}: {event_time_said(given)}."

    return _change(f"added a time to {series.title}", work)


def planner_update_event_time(data: Data, args: Args) -> str:
    given: EventTime = data["event_time"]
    form = changed_event_time(given, _changes(data, args, "event_time"))

    def work() -> str:
        saved = editing.save_event_time(form)
        return f"Changed e{saved.pk} of s{saved.series_id} {saved.series.title}: {event_time_said(saved)}."

    return _change(f"changed a time of {given.series.title}", work)


def planner_add_label(data: Data, _args: Args) -> str:
    form = new_label(data)

    def work() -> str:
        label = editing.save_label(form)
        given = [f" Its time is h{first.pk}." for first in label.times.all()]
        return f"Added l{label.pk} {label.name}.{''.join(given)}"

    return _change(f"added the label {form.cleaned_data['name']}", work)


def planner_update_label(data: Data, args: Args) -> str:
    label: Label = data["label"]
    changes, name = _changes(data, args, "label"), label.name
    form = changed_label(label, changes)

    def work() -> str:
        saved = editing.save_label(form)
        return f"Changed {', '.join(sorted(changes))} of l{saved.pk} {saved.name}."

    return _change(f"edited the label {name}", work)


def planner_add_label_time(data: Data, _args: Args) -> str:
    label: Label = data["label"]
    form = new_label_time(label, data)

    def work() -> str:
        given = editing.save_label_time(form)
        return f"Added h{given.pk} to l{label.pk} {label.name}: {times_of(given, timezone.now())}."

    return _change(f"added time to the label {label.name}", work)


def planner_update_label_time(data: Data, args: Args) -> str:
    given: LabelTime = data["label_time"]
    form = changed_label_time(given, _changes(data, args, "label_time"))

    def work() -> str:
        saved = editing.save_label_time(form)
        return f"Changed h{saved.pk} of l{saved.label_id} {saved.label.name}: {times_of(saved, timezone.now())}."

    return _change(f"changed the time of the label {given.label.name}", work)


def _event(data: Data) -> tuple[Series | LabelTime, str]:
    """What an occurrence is of, and what to call it."""
    timed: Series | LabelTime = data["series"]
    if isinstance(timed, LabelTime):
        return timed, f"h{timed.pk} {timed.label.name}"
    return timed, f"s{timed.pk} {timed.title}"


def _time_of(timed: Series | LabelTime, key: datetime) -> Series | EventTime | LabelTime:
    """An event is named by its series alone: which of its times an occurrence is of follows from its start."""
    return timed if isinstance(timed, LabelTime) else editing.time_at(timed, key)


def planner_set_done(data: Data, _args: Args) -> str:
    target: Step | StepPart = data["id"]
    done = data["done"] is not False
    part, step = (target, target.step) if isinstance(target, StepPart) else (None, target)
    minutes, amount = data["minutes"], data["amount"]
    if minutes is not None and amount is not None:
        raise ToolError('Give "minutes" or "amount", not both.')
    if amount is not None and (part is None or not done):
        raise ToolError('"amount" finishes some of a part: give a part (p<n>) and leave "done" out.')
    if minutes is not None and (part is None or not done):
        raise ToolError('"minutes" finishes some of a part: give a part (p<n>) and leave "done" out.')
    if data["resume"] and minutes is None and amount is None:
        raise ToolError('"resume" goes with "minutes" or "amount".')

    def work() -> str:
        if part is not None and amount is not None:
            some = editing.set_part_amount_done(part, amount, data["resume"] or "hour")
            said = f"{amount} {step.unit} ({some.minutes} min) of {_named(step)} are done"
            if some.finished:
                return f"{said}: the step is finished."
            return f"{said}; the rest {'has no time now' if some.start is None else f'starts {when(some.start)}'}."
        if part is not None and minutes is not None:
            start = editing.set_part_partly_done(part, minutes, data["resume"] or "hour")
            rest = "has no time now" if start is None else f"starts {when(start)}"
            return f"{minutes} min of part p{part.pk} of {_named(step)} are done; the rest {rest}."
        if part is not None:
            editing.set_part_done(part, done)
            what = f"Part p{part.pk} of {_named(step)}"
        else:
            editing.set_done(step, done)
            what = f"Step t{step.pk} {_named(step)}"
        return f"{what} is {'done' if done else 'open again'}."

    label = "finished some of" if minutes is not None or amount is not None else "ticked off" if done else "reopened"
    return _change(f"{label} {step.title}", work)


def planner_move_part(data: Data, _args: Args) -> str:
    part: StepPart = data["part"]

    def work() -> str:
        overlaps = editing.place_part(part, data["start"], data["minutes"])
        part.refresh_from_db()
        if part.done_at is not None:
            return f"Finished p{part.pk} ({_named(part.step)}) is now at {span(part.start, part.end)}."
        return f"Pinned p{part.pk} ({_named(part.step)}) at {span(part.start, part.end)}.{_overlaps(overlaps)}"

    return _change(f"moved {part.step.title}", work)


def planner_unpin(data: Data, _args: Args) -> str:
    part: StepPart = data["part"]
    if not part.pinned:
        raise ToolError(f"p{part.pk} is not pinned.")

    def work() -> str:
        editing.unpin_part(part)
        return f"Unpinned p{part.pk} ({_named(part.step)}): {_placed(part.step)}."

    return _change(f"unpinned {part.step.title}", work)


def planner_move_occurrence(data: Data, _args: Args) -> str:
    timed, name = _event(data)
    if isinstance(timed, Series) and timed.kind == Series.Kind.CHAIN:
        raise ToolError("A chain's work is moved part by part: use planner_move_part.")
    key, start, scope = data["occurrence"], data["start"], data["scope"]

    def work() -> str:
        overlaps = editing.place_occurrence(_time_of(timed, key), key, start, data["minutes"], scope)
        return f"Moved {WHICH[scope]} of {name} to {when(start)}.{_overlaps(overlaps)}"

    return _change(f"moved {timed}", work)


def planner_skip_occurrence(data: Data, _args: Args) -> str:
    timed, name = _event(data)
    if not timed.rrule:
        raise ToolError("Only one occurrence of a recurring event is skipped; a single event is deleted in the app.")
    key = data["occurrence"]

    def work() -> str:
        editing.skip_occurrence(_time_of(timed, key), key)
        return f"Skipped {name} on {when(key)}."

    return _change(f"skipped {timed}", work)


def planner_undo(_data: Data, _args: Args) -> str:
    try:
        return f"Undone: {history.undo()}."
    except PlannerError as error:
        raise ToolError(str(error)) from None
