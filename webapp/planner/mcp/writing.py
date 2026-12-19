"""The tools that change the planner. Each goes through `services/editing` like a page action, and can be undone."""

import typing as t
from collections.abc import Callable
from datetime import timedelta

from django.db import transaction

from webapp.mcp_server.registry import Args, ToolError

from ..models import Series, Step
from ..services import editing, history, scheduler
from ..services.editing import PlannerError
from .arguments import (
    flag,
    imported_form,
    minutes,
    moment,
    new_steps,
    part_of,
    series_form,
    series_of,
    step_form,
    step_of,
    text,
)
from .text import span, step_label, when

BY_ASSISTANT = " (by the assistant)"
WHICH = {"one": "this occurrence", "following": "this and the following ones", "all": "every occurrence"}


def _change(label: str, work: Callable[[], str]) -> str:
    """Run one change like a page action: kept for undo, and the steps it moved reported."""
    before = history.capture()
    with scheduler.record_moves() as moves:
        try:
            said = work()
        except PlannerError as error:
            raise ToolError(str(error)) from None
    revision = history.record_if_changed(label + BY_ASSISTANT, before)
    moved = scheduler.describe_moves(moves, shown_at_most=10)
    return "\n".join(filter(None, [said, moved, "planner_undo takes it back." if revision is not None else None]))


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


def _changes(args: Args, key: str, fixed: tuple[str, ...] = ()) -> Args:
    """The fields to change: every argument but the id (`key`); `fixed` ones can't be changed."""
    changes = {name: value for name, value in args.items() if name != key}
    if not changes:
        raise ToolError("Give at least one field to change (null clears an optional one).")
    for name in fixed:
        if name in changes:
            raise ToolError(f'"{name}" cannot be changed here.')
    return changes


def planner_add_series(args: Args, _user: t.Any) -> str:
    form, step_forms = series_form(args), new_steps(args)

    def work() -> str:
        with transaction.atomic():
            series = editing.save_series(form)
            steps = [editing.add_step(series, step) for step in step_forms]
        lines = [f"Added s{series.pk} {series.title} ({series.kind})."]
        lines.extend(f"t{step.pk} {step_label(step)}: {_placed(step)}" for step in steps)
        return "\n".join(lines)

    return _change(f"added {form.cleaned_data['title']}", work)


def planner_add_step(args: Args, _user: t.Any) -> str:
    series = series_of(args)
    after = step_of(args["after"]).pk if args.get("after") not in (None, "") else None
    form = step_form(args)

    def work() -> str:
        step = editing.add_step(series, form, after=after)
        return f"Added t{step.pk} {step_label(step)} to s{series.pk} {series.title}: {_placed(step)}."

    return _change(f"added a step to {series.title}", work)


def planner_update_step(args: Args, _user: t.Any) -> str:
    step = step_of(args.get("step"))
    changes, title = _changes(args, "step"), step.title
    if step.done_at is not None and set(changes) - {"title", "description"}:
        raise ToolError(f"t{step.pk} is finished: only its title and description can change.")
    form = step_form(changes, step)

    def work() -> str:
        saved = editing.save_step(form)
        deadline = f", by {when(saved.deadline)}" if saved.deadline else ", no deadline of its own"
        return f"Changed t{saved.pk} {_named(saved)}{deadline}: {_placed(saved)}."

    return _change(f"edited {title}", work)


def planner_update_series(args: Args, _user: t.Any) -> str:
    series = series_of(args)
    changes, title = _changes(args, "series", fixed=("kind", "steps")), series.title
    if series.imported:
        other = set(changes) - {"priority", "draining"}
        if other:
            raise ToolError(
                f"s{series.pk} comes from Google Calendar: only its priority and draining can change here "
                f"(not {', '.join(sorted(other))})."
            )
    form = imported_form(changes, series) if series.imported else series_form(changes, series)

    def work() -> str:
        saved = editing.save_series(form)
        return f"Changed {', '.join(sorted(changes))} of s{saved.pk} {saved.title}."

    return _change(f"edited {title}", work)


def planner_set_done(args: Args, _user: t.Any) -> str:
    target = text(args, "id", required=True).lower()
    done = flag(args, "done", True)
    part = part_of(target) if target.startswith("p") else None
    step = part.step if part is not None else step_of(target)

    def work() -> str:
        if part is not None:
            editing.set_part_done(part, done)
            what = f"Part p{part.pk} of {_named(step)}"
        else:
            editing.set_done(step, done)
            what = f"Step t{step.pk} {_named(step)}"
        return f"{what} is {'done' if done else 'open again'}."

    return _change(f"{'ticked off' if done else 'reopened'} {step.title}", work)


def planner_move_part(args: Args, _user: t.Any) -> str:
    part = part_of(args.get("part"))
    start, length = moment(args, "start"), minutes(args, "minutes")

    def work() -> str:
        if length is None:
            overlaps = editing.set_part_time(part, start)
        else:
            overlaps = editing.place_part(part, start, start + timedelta(minutes=length))
        part.refresh_from_db()
        return f"Pinned p{part.pk} ({_named(part.step)}) at {span(part.start, part.end)}.{_overlaps(overlaps)}"

    return _change(f"moved {part.step.title}", work)


def planner_unpin(args: Args, _user: t.Any) -> str:
    part = part_of(args.get("part"))
    if not part.pinned:
        raise ToolError(f"p{part.pk} is not pinned.")

    def work() -> str:
        editing.unpin_part(part)
        return f"Unpinned p{part.pk} ({_named(part.step)}): {_placed(part.step)}."

    return _change(f"unpinned {part.step.title}", work)


def planner_move_occurrence(args: Args, _user: t.Any) -> str:
    series = series_of(args)
    if series.kind == Series.Kind.CHAIN:
        raise ToolError("A chain's work is moved part by part: use planner_move_part.")
    key, start, length = moment(args, "occurrence"), moment(args, "start"), minutes(args, "minutes")
    scope = text(args, "scope") or "one"
    if scope not in WHICH:
        raise ToolError('"scope" must be one, following or all.')

    def work() -> str:
        if length is None:
            overlaps = editing.retime_start(series, key, start, scope)
        else:
            overlaps = editing.retime(series, key, start, start + timedelta(minutes=length), scope)
        return f"Moved {WHICH[scope]} of s{series.pk} {series.title} to {when(start)}.{_overlaps(overlaps)}"

    return _change(f"moved {series.title}", work)


def planner_skip_occurrence(args: Args, _user: t.Any) -> str:
    series = series_of(args)
    if series.kind != Series.Kind.RECURRING:
        raise ToolError("Only one occurrence of a recurring event is skipped; a single event is deleted in the app.")
    key = moment(args, "occurrence")

    def work() -> str:
        editing.skip_occurrence(series, key)
        return f"Skipped s{series.pk} {series.title} on {when(key)}."

    return _change(f"skipped {series.title}", work)


def planner_undo(_args: Args, _user: t.Any) -> str:
    try:
        return f"Undone: {history.undo()}."
    except PlannerError as error:
        raise ToolError(str(error)) from None
