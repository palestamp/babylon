"""Trying changes without saving them: plan with series added or removed, and say what would be different."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import count

from django.utils import timezone

from webapp.mcp_server.registry import Args, ToolError

from ..models import Series, Step
from ..services import scheduler
from ..services.scheduler import Occurrence, Plan, Snapshot
from ..step_panel import NO_TIME
from .forms import Data, new_series
from .text import span, step_label, when, zone

SHOWN_CHANGES = 20  # lines of "what else moves"
SHOWN_EVENTS = 5  # occurrences of a new event


@dataclass
class Draft:
    """A series that isn't saved. Its rows have ids below zero, which no stored row has."""

    series: Series
    steps: list[Step]
    waits: list[tuple[int, int]]


def _draft(data: Data, ids: Iterable[int], now: datetime) -> Draft:
    (form, step_forms), pks = new_series(data), iter(ids)
    series: Series = form.save(commit=False)
    series.pk, series.created_at = next(pks), now
    steps = []
    for position, step_form in enumerate(step_forms, start=1):
        step: Step = step_form.save(commit=False)
        step.pk, step.series, step.position = next(pks), series, position
        steps.append(step)
    return Draft(series, steps, [(series.pk, need.pk) for need in form.cleaned_data["depends_on"]])


def _tried(stored: Snapshot, drafts: list[Draft], removed: set[int]) -> Snapshot:
    """The stored rows without the series removed, and with the drafts."""
    steps = [step for step in stored.steps if step.series_id not in removed]
    kept = {step.pk for step in steps}
    times = [given for given in stored.event_times if given.series_id not in removed]
    left = {given.pk for given in times}
    return Snapshot(
        series=[s for s in stored.series if s.pk not in removed] + [draft.series for draft in drafts],
        steps=steps + [*draft.steps for draft in drafts],
        skips=[skip for skip in stored.skips if skip.series_id not in removed],
        parts=[part for part in stored.parts if part.step_id in kept],
        dependencies=[pair for pair in stored.dependencies if not removed & set(pair)]
        + [*draft.waits for draft in drafts],
        retimes=[retime for retime in stored.retimes if retime.series_id not in removed],
        label_times=stored.label_times,
        label_skips=stored.label_skips,
        label_retimes=stored.label_retimes,
        event_times=times,
        event_skips=[skip for skip in stored.event_skips if skip.time_id in left],
        event_retimes=[retime for retime in stored.event_retimes if retime.time_id in left],
        work=stored.work,
    )


def _placed(step: Step, plan: Plan) -> str:
    placement = plan.placements[step.pk]
    if placement.unplaceable or placement.start is None:
        return f"cannot place ({placement.reason or NO_TIME})"
    return f"{span(placement.start, placement.end)}{' late' if placement.late else ''}"


def _named(step: Step, titles: dict[int, str]) -> str:
    return f"{titles[step.series_id]} – {step_label(step)}"


def _new(draft: Draft, plan: Plan) -> list[str]:
    """Where a new series would go."""
    series = draft.series
    lines = [f"new: {series.title} ({series.kind})"]
    if series.kind == Series.Kind.CHAIN:
        titles = {series.pk: series.title}
        return lines + [f"  {_named(step, titles)}: {_placed(step, plan)}" for step in draft.steps]
    events = [o for o in plan.occurrences if o.series.pk == series.pk][:SHOWN_EVENTS]
    return lines + [f"  {span(o.start, o.end)}{f' ({o.why})' if o.overlaps else ''}" for o in events]


def _moved(steps: list[Step], titles: dict[int, str], before: Plan, after: Plan) -> list[str]:
    """The steps in both plans that would go somewhere else."""
    lines = []
    by_pk = {step.pk: step for step in steps}
    for pk, old in before.placements.items():  # the chains that go first, first
        if pk in after.placements:
            step, new = by_pk[pk], after.placements[pk]
            if (old.start, old.end, old.late) != (new.start, new.end, new.late):
                lines.append(f"  {_named(step, titles)}: {_placed(step, before)} -> {_placed(step, after)}")
    return lines


def _newly_overlapping(before: Plan, after: Plan) -> list[str]:
    """The events that are clear now, and would be under something of higher priority."""

    def events(plan: Plan) -> dict[tuple[int, int | None, datetime | None], Occurrence]:
        return {(o.series.pk, o.time.pk if o.time else None, o.key): o for o in plan.occurrences if o.step is None}

    clear = {key for key, o in events(before).items() if not o.overlaps}
    return [
        f"  {o.series.title} {when(o.start)}: {o.why}"
        for key, o in events(after).items()
        if o.overlaps and key in clear
    ]


def planner_what_if(data: Data, _args: Args) -> str:
    now, ids = timezone.now(), count(-1, -1)
    drafts = [_draft(item, ids, now) for item in data["add"] or []]
    removed = set(data["remove"] or [])
    stored, limits = scheduler.load(), scheduler.stored_limits()
    titles = {series.pk: series.title for series in stored.series}
    if unknown := sorted(removed - titles.keys()):
        raise ToolError(f"There is no series {', '.join(f's{pk}' for pk in unknown)}.")
    before = scheduler.plan_for(stored, now, limits)
    after = scheduler.plan_for(_tried(stored, drafts, removed), now, limits)

    changes = _moved(stored.steps, titles, before, after) + _newly_overlapping(before, after)
    lines = ["Nothing was saved.", *[*_new(draft, after) for draft in drafts]]
    lines.append(f"Your plan changes in {len(changes)} place(s)" + (":" if changes else "."))
    lines += changes[:SHOWN_CHANGES]
    if len(changes) > SHOWN_CHANGES:
        lines.append(f"  ... and {len(changes) - SHOWN_CHANGES} more")
    lines.append(
        f"late before: {len(before.late)}, after: {len(after.late)}; cannot place before: "
        f"{len(before.unplaceable)}, after: {len(after.unplaceable)}"
    )
    if after.warning:
        lines.append(f"warning: {after.warning}")
    lines.append(f"times: {zone()}")
    return "\n".join(lines)
