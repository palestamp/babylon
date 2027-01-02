"""The database side of planning: rows in, the solver's plan out, and the plan stored.

The algorithm itself is `planner.solver` (pure, no Django; its docstring explains how a plan is made). This
module

* loads the rows (`load`) and the settings (`stored_limits`) and turns them into a `solver.Problem`;
* joins the solver's `Plan`, which only holds ids, back to the loaded models for pages (`Plan`,
  `Occurrence`: `occurrence.series` and `.step` are model instances);
* stores the plan (`replan`): step times and flags, and one `StepPart` row per part. Call it after every
  change.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cached_property

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .. import solver
from ..models import (
    DayBudget,
    EventTime,
    EventTimeRetime,
    EventTimeSkip,
    Label,
    LabelTime,
    LabelTimeRetime,
    LabelTimeSkip,
    Series,
    SeriesRetime,
    Skip,
    Step,
    StepPart,
)
from ..solver import DEFAULT_HORIZON, NO_LIMITS, Limits, PartPlan, Placement, hm, in_minutes
from . import config, work_calendar
from .local_time import local_clock
from .work_calendar import WorkCalendar

__all__ = [
    "DEFAULT_HORIZON",
    "NO_LIMITS",
    "Limits",
    "LabelHours",
    "LabelOccurrence",
    "Moved",
    "Occurrence",
    "PartPlan",
    "Placement",
    "Plan",
    "Snapshot",
    "current",
    "current_synced",
    "hm",
    "label_occurrences_of",
    "load",
    "movable_part_pks",
    "next_part_pks",
    "occurrences_of",
    "record_moves",
    "replan",
    "settle",
    "stored_limits",
]


# the solver knows a label's time, and a further time of an event, by an id from here down: no series has it
LABEL_TIMES = -1_000_000_000
EVENT_TIMES = -2_000_000_000
RENUMBERING = 10_000  # added to the index of parts while they are renumbered: above any real one


@dataclass
class Snapshot:
    """The stored rows a plan is made from."""

    series: list[Series]
    steps: list[Step]
    skips: list[Skip]
    parts: list[StepPart]
    dependencies: list[tuple[int, int]]  # (chain, chain it waits for)
    retimes: list[SeriesRetime] = field(default_factory=list)
    label_times: list[LabelTime] = field(default_factory=list)
    label_skips: list[LabelTimeSkip] = field(default_factory=list)
    label_retimes: list[LabelTimeRetime] = field(default_factory=list)
    event_times: list[EventTime] = field(default_factory=list)  # of the series in `series`
    event_skips: list[EventTimeSkip] = field(default_factory=list)
    event_retimes: list[EventTimeRetime] = field(default_factory=list)
    work: WorkCalendar | None = None  # when your work calendar is busy, if it is read


@dataclass(frozen=True)
class Occurrence:
    """A `solver.Event` with its series and step as models, for pages."""

    series: Series
    start: datetime
    end: datetime
    step: Step | None = None
    part: int = 1  # of a step: 1-based number of this part...
    parts: int = 1  # ...out of this many
    late: bool = False  # a step that ends after its deadline, or has no room before later work you pinned
    no_room: bool = False  # the latter: it takes no time, and stands right before that pin only to be seen
    done: bool = False  # a finished part
    moved_from: datetime | None = None  # a recurring occurrence held at another time this once: where it was
    key: datetime | None = None  # a single or recurring occurrence: the start its rule gives (what pages post)
    natural_minutes: int = 0  # ...and the length it has unless you resized this one
    skip_pk: int | None = None  # the stored change behind that, to undo it
    part_pk: int | None = None  # the stored part of a step this is, if it has one
    pinned: bool = False  # you put it here (a part, or an occurrence you moved): it stays where it is
    why: str = ""  # why this part is where it is
    overlaps: tuple[tuple[datetime, datetime, str], ...] = ()  # partly under something of higher priority
    time: EventTime | None = None  # of an event with several: the one this belongs to, unless it is the series' own
    several: bool = False  # the event has several times

    @property
    def timed(self) -> Series | EventTime:
        """What holds its rule, and how you changed it."""
        return self.time or self.series

    @property
    def length_text(self) -> str:
        """The length for people: "4 h 35 min"."""
        return hm(self.end - self.start)

    @property
    def minutes(self) -> int:
        """Length in minutes."""
        return in_minutes(self.end - self.start)

    @property
    def takes_time(self) -> bool:
        """Nothing else can have this time: not so for work without room before a pin."""
        return not self.no_room

    @property
    def assumed(self) -> bool:
        """No known meeting: working hours kept free of chains while the work calendar can't be read."""
        return self.series.kind == Series.Kind.BUSY and self.why == work_calendar.UNREAD


@dataclass(frozen=True)
class LabelOccurrence:
    """Where a label lies once. No `Occurrence`: it takes no time, so nothing overlaps it."""

    time: LabelTime
    start: datetime
    end: datetime
    key: datetime  # the start its rule gives (what pages post)
    natural_minutes: int  # the length it has unless you resized this one
    moved_from: datetime | None = None  # you hold it at another time this once: where it was
    skip_pk: int | None = None  # the stored change behind that, to undo it

    @property
    def label(self) -> Label:
        return self.time.label

    @property
    def pinned(self) -> bool:
        return self.moved_from is not None

    @property
    def minutes(self) -> int:
        return in_minutes(self.end - self.start)


@dataclass(frozen=True)
class LabelHours:
    """Where a label lies in one stretch, as pages draw it. Times of a label that overlap are one; each can still be
    moved or skipped by itself."""

    label: Label
    start: datetime
    end: datetime
    times: tuple[LabelOccurrence, ...]  # what it is made of, by start

    @property
    def only(self) -> LabelOccurrence | None:
        """The time it is, unless it is made of several."""
        return self.times[0] if len(self.times) == 1 else None

    @property
    def pinned(self) -> bool:
        return any(lies.pinned for lies in self.times)


def label_hours(times: Iterable[LabelOccurrence]) -> list[LabelHours]:
    """By start. Times that only touch stay apart, or a label that lies all day, every day would be one without end."""
    found: list[LabelHours] = []
    last: dict[int, int] = {}  # label -> its last stretch
    for lies in sorted(times, key=lambda lies: (lies.start, lies.end)):
        index = last.get(lies.label.pk)
        if index is not None and lies.start < found[index].end:
            before = found[index]
            found[index] = replace(before, end=max(before.end, lies.end), times=(*before.times, lies))
        else:
            last[lies.label.pk] = len(found)
            found.append(LabelHours(lies.label, lies.start, lies.end, (lies,)))
    return found


@dataclass
class Plan:
    """A `solver.Plan` for pages: occurrences and steps as models."""

    occurrences: list[Occurrence] = field(default_factory=list)  # by start; chain steps included
    label_times: list[LabelOccurrence] = field(default_factory=list)  # by start: where your labels lie
    placements: dict[int, Placement] = field(default_factory=dict)  # step pk -> where it went
    unplaceable: list[Step] = field(default_factory=list)  # steps that fit nowhere within the horizon
    late: list[Step] = field(default_factory=list)  # steps placed after their deadline
    waiting_for: dict[int, list[int]] = field(default_factory=dict)  # chain id -> the unfinished chains it waits for
    limits: Limits = NO_LIMITS  # what the plan was made with (the pages show the daily budget)
    notes: dict[int, list[str]] = field(default_factory=dict)  # chain -> why it is late, and what was tried
    warning: str = ""  # what the plan doesn't know: the work calendar can't be read

    @cached_property
    def label_hours(self) -> list[LabelHours]:
        """Where your labels lie, for what shows them."""
        return label_hours(self.label_times)


# --- rows -> problem


def _label_spec(label: Label) -> solver.Label:
    outside = [solver.Label(other.pk, other.name) for other in label.outside.all()] if label.all_time else []
    return solver.Label(label.pk, label.name, label.all_time, tuple(outside))


def _series_spec(series: Series) -> solver.SeriesSpec:
    return solver.SeriesSpec(
        id=series.pk,
        title=series.title,
        kind=solver.Kind(series.kind),
        priority=series.priority,
        created_at=series.created_at,
        draining=series.draining,
        start=series.start,
        duration_minutes=series.duration_minutes,
        rrule=series.rrule,
        until=series.until,
        allowed_weekdays=series.allowed_weekdays,
        not_before=series.not_before,
        deadline=series.deadline,
        spread=series.spread,
        label=_label_spec(series.label) if series.label is not None else None,
    )


def _label_time_spec(given: LabelTime) -> solver.SeriesSpec:
    """The solver lays a label's time out as it does events, but gives it no time."""
    return solver.SeriesSpec(
        id=LABEL_TIMES - given.pk,
        title=given.label.name,
        kind=solver.Kind.RECURRING if given.repeats else solver.Kind.SINGLE,
        start=given.start,
        duration_minutes=given.duration_minutes,
        rrule=given.rrule,
        until=given.until,
        label=_label_spec(given.label),
    )


def _event_time_spec(given: EventTime, series: Series) -> solver.SeriesSpec:
    """To the solver a further time of an event is an event like it."""
    return replace(
        _series_spec(series),
        id=EVENT_TIMES - given.pk,
        start=given.start,
        duration_minutes=given.duration_minutes,
        rrule=given.rrule,
        until=given.until,
    )


def _step_spec(step: Step) -> solver.StepSpec:
    return solver.StepSpec(
        id=step.pk,
        series_id=step.series_id,
        position=step.position,
        title=step.title,
        duration_minutes=step.duration_minutes,
        done_at=step.done_at,
        start=step.start,
        end=step.end,
        splittable=step.splittable,
        min_part_minutes=step.min_part_minutes,
        not_before=step.not_before,
        pinned_not_before=step.pinned_not_before,
        deadline=step.deadline,
    )


def _part_spec(part: StepPart) -> solver.PartSpec:
    return solver.PartSpec(
        part.pk, part.step_id, part.index, part.start, part.end, part.done_at, part.pinned, part.no_room
    )


def _owner(change: Skip | SeriesRetime | EventTimeSkip | EventTimeRetime | LabelTimeSkip | LabelTimeRetime) -> int:
    """The solver's id of what was changed."""
    match change:
        case Skip() | SeriesRetime():
            return change.series_id
        case EventTimeSkip() | EventTimeRetime():
            return EVENT_TIMES - change.time_id
        case _:
            return LABEL_TIMES - change.time_id


def _change(skip: Skip | EventTimeSkip | LabelTimeSkip) -> solver.OccurrenceChange:
    return solver.OccurrenceChange(skip.pk, _owner(skip), skip.original_start, skip.moved_to, skip.duration_minutes)


def _retime(retime: SeriesRetime | EventTimeRetime | LabelTimeRetime) -> solver.Retime:
    return solver.Retime(_owner(retime), retime.effective_from, retime.shift_minutes, retime.duration_minutes)


def _whole_minute(moment: datetime) -> datetime:
    """`moment`, or the next whole minute after it: never before something that was just ticked off."""
    return (moment + timedelta(minutes=1, microseconds=-1)).replace(second=0, microsecond=0)


def problem_from(
    snapshot: Snapshot, now: datetime, limits: Limits, horizon: timedelta = DEFAULT_HORIZON
) -> solver.Problem:
    """The solver's view of the stored rows, in the current time zone. `now` counts from the next whole minute, so
    that reads within a minute of unchanged rows ask the same question (see `_solve_again`)."""
    events = {series.pk: series for series in snapshot.series}
    problem = solver.Problem(
        now=_whole_minute(now),
        tz=timezone.get_current_timezone(),
        series=[
            *(_series_spec(series) for series in snapshot.series if series.kind != Series.Kind.BUSY),
            *(_event_time_spec(given, events[given.series_id]) for given in snapshot.event_times),
            *(_label_time_spec(given) for given in snapshot.label_times),
        ],
        steps=[_step_spec(step) for step in snapshot.steps],
        parts=[_part_spec(part) for part in snapshot.parts],
        changes=[
            *map(_change, snapshot.skips),
            *map(_change, snapshot.event_skips),
            *map(_change, snapshot.label_skips),
        ],
        retimes=[
            *map(_retime, snapshot.retimes),
            *map(_retime, snapshot.event_retimes),
            *map(_retime, snapshot.label_retimes),
        ],
        dependencies=snapshot.dependencies,
        limits=limits,
        horizon=horizon,
    )
    work = snapshot.work
    row = next((series for series in snapshot.series if work is not None and series.pk == work.series_id), None)
    if work is None or row is None:
        return problem
    # last: what of it is taken depends on the rest
    invited = {series.pk for series in snapshot.series if series.google_event_id is not None}
    busy = replace(_series_spec(row), times=work.taken(problem, invited))
    return replace(problem, series=[*problem.series, busy])


# --- plan -> models


def _occurrence(
    event: solver.Event, series: Series, step: Step | None, time: EventTime | None, several: bool
) -> Occurrence:
    return Occurrence(
        series,
        event.start,
        event.end,
        step=step,
        part=event.part,
        parts=event.parts,
        late=event.late,
        no_room=event.no_room,
        done=event.done,
        moved_from=event.moved_from,
        key=event.key,
        natural_minutes=event.natural_minutes,
        skip_pk=event.change_id,
        part_pk=event.part_id,
        pinned=event.pinned,
        why=event.why,
        overlaps=event.overlaps,
        time=time,
        several=several,
    )


def _label_occurrence(event: solver.Event, given: LabelTime) -> LabelOccurrence:
    assert event.key is not None  # (only a part of a chain has none)
    return LabelOccurrence(
        given, event.start, event.end, event.key, event.natural_minutes, event.moved_from, event.change_id
    )


def _for_pages(solved: solver.Plan, snapshot: Snapshot) -> Plan:
    series = {s.pk: s for s in snapshot.series}
    steps = {s.pk: s for s in snapshot.steps}
    given = {LABEL_TIMES - each.pk: each for each in snapshot.label_times}
    times = {EVENT_TIMES - each.pk: each for each in snapshot.event_times}
    several = {each.series_id for each in snapshot.event_times}
    occurrences = []
    for e in solved.events:
        if e.series_id in given:
            continue
        time = times.get(e.series_id)
        pk = time.series_id if time is not None else e.series_id
        step = steps[e.step_id] if e.step_id is not None else None
        occurrences.append(_occurrence(e, series[pk], step, time, pk in several))
    return Plan(
        occurrences=occurrences,
        label_times=[_label_occurrence(e, given[e.series_id]) for e in solved.events if e.series_id in given],
        placements=solved.placements,
        unplaceable=[steps[pk] for pk in solved.unplaceable],
        late=[steps[pk] for pk in solved.late],
        waiting_for=_still_waiting(solved.waiting_for, snapshot.steps),
        limits=solved.limits,
        notes=solved.notes,
    )


def _still_waiting(waiting: dict[int, list[int]], steps: Iterable[Step]) -> dict[int, list[int]]:
    """Without the chains that have every step done: nothing waits for those any more. One without steps stays."""
    is_open: dict[int, bool] = {}
    for step in steps:
        is_open[step.series_id] = is_open.get(step.series_id, False) or step.done_at is None
    left = {pk: [need for need in needs if is_open.get(need, True)] for pk, needs in waiting.items()}
    return {pk: needs for pk, needs in left.items() if needs}


# The last stored calendar this process planned, and its plan. The solver is pure and a `Problem` holds everything it
# reads (the time included), so an equal problem has this plan, whoever changed the rows: nothing to invalidate.
_last_solved: list[tuple[solver.Problem, solver.Plan]] = []  # at most one


def _solve_again(problem: solver.Problem) -> solver.Plan:
    """`solver.solve`, unless this is the problem solved last. The answer is shared: don't change it."""
    for asked, answered in _last_solved[:]:  # (a copy: another thread may replace it)
        if asked == problem:
            return answered
    solved = solver.solve(problem)
    _last_solved[:] = [(problem, solved)]
    return solved


def forget_plan() -> None:
    """Drop the remembered plan (for tests that count solving)."""
    _last_solved.clear()


def plan_for(
    snapshot: Snapshot,
    now: datetime,
    limits: Limits,
    horizon: timedelta = DEFAULT_HORIZON,
    solve: Callable[[solver.Problem], solver.Plan] | None = None,
) -> Plan:
    """Plan these rows (nothing is read or written)."""
    plan = _for_pages((solve or solver.solve)(problem_from(snapshot, now, limits, horizon)), snapshot)
    plan.warning = snapshot.work.warning(now) if snapshot.work is not None else ""
    return plan


# --- reading


def next_part_pks(snapshot: Snapshot) -> dict[int, int]:
    """For each chain, the stored part you can act on: the first unfinished part of its first open step."""
    open_steps: dict[int, int] = {}  # series pk -> its first open step
    for step in sorted(snapshot.steps, key=lambda s: (s.series_id, s.position)):
        if step.done_at is None:
            open_steps.setdefault(step.series_id, step.pk)
    current_step = {step_pk: series_pk for series_pk, step_pk in open_steps.items()}
    found: dict[int, int] = {}
    for part in sorted(snapshot.parts, key=lambda p: p.index):
        series_pk = current_step.get(part.step_id)
        if series_pk is not None and part.done_at is None:
            found.setdefault(series_pk, part.pk)
    return found


def movable_part_pks(snapshot: Snapshot) -> set[int]:
    """Every stored part you can move by hand: the unfinished parts of the steps that are not finished."""
    open_steps = {step.pk for step in snapshot.steps if step.done_at is None}
    return {part.pk for part in snapshot.parts if part.done_at is None and part.step_id in open_steps}


def load() -> Snapshot:
    snapshot = Snapshot(
        list(Series.objects.select_related("label").prefetch_related("label__outside")),
        list(Step.objects.all()),
        list(Skip.objects.all()),
        list(StepPart.objects.all()),
        list(Series.depends_on.through.objects.values_list("from_series_id", "to_series_id")),
        list(SeriesRetime.objects.all()),
        list(LabelTime.objects.select_related("label")),
        list(LabelTimeSkip.objects.all()),
        list(LabelTimeRetime.objects.all()),
        list(EventTime.objects.all()),
        list(EventTimeSkip.objects.all()),
        list(EventTimeRetime.objects.all()),
    )
    if work_calendar.configured():
        row = next((series for series in snapshot.series if series.kind == Series.Kind.BUSY), None)
        if row is None:  # only once: also what was never read has to take time
            row = work_calendar.series()
            snapshot.series.insert(0, row)
        snapshot.work = work_calendar.load(row, {given.label_id for given in snapshot.label_times})
    return snapshot


def stored_limits() -> Limits:
    """A missing day uses the global budget. None means unlimited, a zero timedelta allows no draining work."""
    days = {
        day: timedelta(minutes=minutes) if minutes is not None else None
        for day, minutes in DayBudget.objects.values_list("date", "minutes")
    }
    return replace(usual_limits(config.values()), days=days)


def usual_limits(stored: dict[str, int]) -> Limits:
    """What the settings say of any day without a budget of its own."""
    block, daily = stored["max_block_minutes"], stored["max_daily_minutes"]
    return Limits(
        timedelta(minutes=block) if block > 0 else None,
        None if daily == config.UNLIMITED else timedelta(minutes=daily),
        stored["rest_minutes_per_hour"],
        timedelta(minutes=stored["max_rest_minutes"]),
        timedelta(hours=stored["freeze_hours"]),
    )


def stored_problem(now: datetime | None = None) -> solver.Problem:
    """What the solver is asked to plan now (for `planner.rules`)."""
    return problem_from(load(), now or timezone.now(), stored_limits())


def current(now: datetime | None = None, limits: Limits | None = None) -> tuple[Snapshot, Plan]:
    """The plan for what is stored now, without saving it (for pages)."""
    snapshot = load()
    return snapshot, plan_for(snapshot, now or timezone.now(), limits or stored_limits(), solve=_solve_again)


def occurrences_of(series: Series) -> list[Occurrence]:
    """The occurrences of one event, at all its times, where they are now. Events never move for anything, so this is
    quick: nothing else is planned (what they overlap isn't known)."""
    snapshot = Snapshot(
        [series],
        [],
        list(series.skips.all()),
        [],
        [],
        list(series.retimes.all()),
        event_times=list(EventTime.objects.filter(series=series)),
        event_skips=list(EventTimeSkip.objects.filter(time__series=series)),
        event_retimes=list(EventTimeRetime.objects.filter(time__series=series)),
    )
    return plan_for(snapshot, timezone.now(), NO_LIMITS).occurrences


def label_occurrences_of(given: LabelTime) -> list[LabelOccurrence]:
    """The same for a label's time."""
    snapshot = Snapshot([], [], [], [], [], [], [given], list(given.skips.all()), list(given.retimes.all()))
    return plan_for(snapshot, timezone.now(), NO_LIMITS).label_times


# --- storing


@dataclass(frozen=True)
class Moved:
    """A step whose first part now starts somewhere else (None: it had no time, or has none now)."""

    step_pk: int
    label: str  # "Series – 2. Title"
    before: datetime | None
    after: datetime | None


_move_log: ContextVar[list[Moved] | None] = ContextVar("planner_move_log", default=None)


@contextmanager
def record_moves() -> Iterator[list[Moved]]:
    """Collect the steps every `replan()` inside the block moves (what a page tells you after an action)."""
    moves: list[Moved] = []
    token = _move_log.set(moves)
    try:
        yield moves
    finally:
        _move_log.reset(token)


def describe_moves(moves: list[Moved], shown_at_most: int = 4) -> str | None:
    """ "Plan updated: 3 steps moved: Driving – 2. Ch7 Thu 19:00 → Fri 18:30; …", or None if nothing moved."""

    def when(moment: datetime | None) -> str:
        return "no time" if moment is None else local_clock(moment)

    merged: dict[int, Moved] = {}  # a step moved twice in one action counts once, from where it began
    for move in moves:
        first = merged.get(move.step_pk, move)
        merged[move.step_pk] = replace(move, before=first.before)
    shown = [m for m in merged.values() if m.before not in (None, m.after)]  # a new step isn't a move
    if not shown:
        return None
    parts = [f"{m.label} {when(m.before)} \u2192 {when(m.after)}" for m in shown[:shown_at_most]]
    more = f"; and {len(shown) - shown_at_most} more" if len(shown) > shown_at_most else ""
    plural = "s" if len(shown) != 1 else ""
    return f"Plan updated: {len(shown)} step{plural} moved: {'; '.join(parts)}{more}."


@dataclass
class _Changes:
    """What differs between the stored steps and parts and a fresh plan."""

    moved: list[Moved] = field(default_factory=list)  # steps whose first part starts elsewhere
    changed: list[Step] = field(default_factory=list)  # steps whose parts or time differ
    summary: list[Step] = field(default_factory=list)  # steps whose start, end or flags differ
    to_update: list[StepPart] = field(default_factory=list)
    renumbered: list[int] = field(default_factory=list)  # those of them that get another index
    to_create: list[StepPart] = field(default_factory=list)
    to_delete: list[int] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.changed)


def _diff(snapshot: Snapshot, result: Plan) -> _Changes:
    """Compare the stored plan with a fresh one. Existing part rows are reused (the plan names them, so a
    pin and a calendar id stay with their part), extra parts are created and surplus unfinished ones deleted. Updates the loaded objects."""
    stored: dict[int, list[StepPart]] = defaultdict(list)
    for part in sorted(snapshot.parts, key=lambda p: p.index):
        stored[part.step_id].append(part)
    changes = _Changes()
    titles = {series.pk: series.title for series in snapshot.series}
    for step in snapshot.steps:
        placement = result.placements.get(step.pk)
        if placement is None:
            continue
        existing = {part.pk: part for part in stored[step.pk]}
        touched = False
        for index, wanted in enumerate(placement.parts):
            if wanted.pk is not None:
                part = existing.pop(wanted.pk)
                if part.index != index:
                    changes.renumbered.append(part.pk)
                new = (index, wanted.start, wanted.end, wanted.no_room)
                if (part.index, part.start, part.end, part.no_room) != new:
                    part.index, part.start, part.end, part.no_room = new
                    changes.to_update.append(part)
                    touched = True
            else:
                changes.to_create.append(
                    StepPart(
                        step=step,
                        index=index,
                        start=wanted.start,
                        end=wanted.end,
                        done_at=step.done_at,
                        no_room=wanted.no_room,
                    )
                )
                touched = True
        surplus = [part.pk for part in existing.values() if part.done_at is None]
        changes.to_delete.extend(surplus)
        touched = touched or bool(surplus)
        if step.start != placement.start:
            changes.moved.append(
                Moved(
                    step.pk,
                    f"{titles.get(step.series_id, '')} – {step.position}. {step.title}",
                    step.start,
                    placement.start,
                )
            )
        if (step.start, step.end, step.unplaceable, step.late) != (
            placement.start,
            placement.end,
            placement.unplaceable,
            placement.late,
        ):
            step.start, step.end = placement.start, placement.end
            step.unplaceable, step.late = placement.unplaceable, placement.late
            changes.summary.append(step)
            touched = True
        if touched:
            changes.changed.append(step)
    return changes


@dataclass(frozen=True)
class Settled:
    """What is stored after a re-plan: the rows, the plan they hold, and the steps whose parts or time changed."""

    snapshot: Snapshot
    plan: Plan
    changed: list[Step]


def settle(now: datetime | None = None, limits: Limits | None = None) -> Settled:
    """Re-place everything and save what changed."""
    with transaction.atomic():
        snapshot, result = current(now, limits)
        changes = _diff(snapshot, result)
        if changes.to_delete:
            StepPart.objects.filter(pk__in=changes.to_delete).delete()
        if changes.renumbered:  # out of the way first: an index is unique within its step at every moment
            StepPart.objects.filter(pk__in=changes.renumbered).update(index=F("index") + RENUMBERING)
        if changes.to_update:
            StepPart.objects.bulk_update(changes.to_update, ["index", "start", "end", "no_room"])
        if changes.to_create:
            StepPart.objects.bulk_create(changes.to_create)
        if changes.summary:
            Step.objects.bulk_update(changes.summary, ["start", "end", "unplaceable", "late"])
    if changes.to_create or changes.to_delete:
        deleted = set(changes.to_delete)
        snapshot.parts = [*(part for part in snapshot.parts if part.pk not in deleted), *changes.to_create]
        result = _with_rows(result, changes.to_create)
    log = _move_log.get()
    if log is not None:
        log.extend(changes.moved)
    return Settled(snapshot, result, changes.changed)


def _with_rows(result: Plan, created: list[StepPart]) -> Plan:
    """The plan, with the rows its new parts have got."""
    rows = {(part.step_id, part.index): part.pk for part in created}
    return replace(
        result,
        occurrences=[
            o if o.step is None else replace(o, part_pk=rows.get((o.step.pk, o.part - 1), o.part_pk))
            for o in result.occurrences
        ],
        placements={
            pk: replace(
                placement,
                parts=tuple(replace(p, pk=rows.get((pk, index), p.pk)) for index, p in enumerate(placement.parts)),
            )
            for pk, placement in result.placements.items()
        },
    )


def replan(now: datetime | None = None, limits: Limits | None = None) -> list[Step]:
    """Re-place everything and save what changed; returns the steps whose parts or time changed."""
    return settle(now, limits).changed


def current_synced(now: datetime | None = None) -> tuple[Snapshot, Plan]:
    """Like `current`, but first brings the stored plan up to date if it has gone stale (time passed, or the
    rules changed since the last write), so what a page shows is what is stored and every part has its row."""
    now = now or timezone.now()
    limits = stored_limits()
    snapshot, result = current(now, limits)
    if _diff(snapshot, result):
        settled = settle(now, limits)  # (read again: somebody may have written since)
        snapshot, result = settled.snapshot, settled.plan
    return snapshot, result
