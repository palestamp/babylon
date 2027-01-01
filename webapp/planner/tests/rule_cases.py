"""Small calendars and hand-made plans for the tests of the rules."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from planner.solver import (
    Event,
    Kind,
    Limits,
    PartPlan,
    PartSpec,
    Placement,
    Plan,
    Problem,
    SeriesSpec,
    StepSpec,
    solve,
)

from .helpers import AMS, NOW, asked, at

HOUR = timedelta(hours=1)
Case = tuple[Problem, Plan]


# --- small calendars on Monday 7 December, from 07:00


def chain(pk: int = 1, **fields: object) -> SeriesSpec:
    return replace(SeriesSpec(pk, f"Chain {pk}", Kind.CHAIN, priority=5), **fields)  # type: ignore[arg-type]


def event(pk: int, start: datetime, minutes: int = 60, **fields: object) -> SeriesSpec:
    given = SeriesSpec(pk, f"Event {pk}", Kind.SINGLE, start=start, duration_minutes=minutes)
    return replace(given, **fields)  # type: ignore[arg-type]


def ask(*series: SeriesSpec, steps: list[StepSpec] | None = None, **fields: object) -> Problem:
    """A problem; without `steps`, every chain has one step of an hour."""
    if steps is None:
        steps = [StepSpec(s.id * 10, s.id, 1) for s in series if s.is_chain]
    problem = asked(NOW, AMS, list(series), steps, horizon=timedelta(days=7))
    return replace(problem, **fields)  # type: ignore[arg-type]


def two_steps(**fields: object) -> Problem:
    return ask(chain(), steps=[StepSpec(10, 1, 1), StepSpec(11, 1, 2)], **fields)


def pinned(step: int, start: datetime, hours: int = 1) -> PartSpec:
    return PartSpec(step, step, 0, start, start + hours * HOUR, pinned=True)


def made_for(made: Problem, checked: Problem) -> Case:
    """The plan of a solver that doesn't know what `checked` asks beyond `made`."""
    return checked, solve(made)


def with_part(problem: Problem, step: int, start: datetime | None = None, **fields: object) -> Case:
    """The plan with the first part of a step changed, on the calendar too."""
    plan = solve(problem)
    part = plan.placements[step].parts[0]
    if start is not None:
        fields |= {"start": start, "end": start + part.length}
    changed: PartPlan = replace(part, **fields)  # type: ignore[arg-type]
    placement = plan.placements[step]
    plan.placements[step] = replace(placement, parts=(changed, *placement.parts[1:]))
    for index, shown in enumerate(plan.events):
        if shown.step_id == step and shown.part == 1:
            plan.events[index] = replace(shown, start=changed.start, end=changed.end)
    return problem, plan


def with_event(problem: Problem, series: int, **fields: object) -> Case:
    plan = solve(problem)
    plan.events = [
        replace(e, **fields) if e.series_id == series else e  # type: ignore[arg-type]
        for e in plan.events
    ]
    return problem, plan


def with_events(problem: Problem, keep: Callable[[Event], bool]) -> Case:
    plan = solve(problem)
    plan.events = [e for e in plan.events if keep(e)]
    return problem, plan


# --- plans you write down yourself


def plan_with(problem: Problem, hours: dict[int, list[datetime]]) -> Plan:
    """A plan with these hours of work for each step, whatever the solver would do."""
    plan = solve(replace(problem, series=[s for s in problem.series if not s.is_chain], steps=[], dependencies=()))
    due = {series.id: series.deadline for series in problem.series}
    for step in problem.steps:
        until = min((d for d in (step.deadline, due[step.series_id]) if d is not None), default=None)
        parts = tuple(
            PartPlan(start, start + HOUR, why="by the rules", late=until is not None and start + HOUR > until)
            for start in hours[step.id]
        )
        late = any(part.late for part in parts)
        start, end = (parts[0].start, parts[-1].end) if parts else (None, None)
        plan.placements[step.id] = Placement(start, end, parts=parts, late=late)
        plan.late += [step.id] if late else []
        plan.events += [
            Event(step.series_id, p.start, p.end, step_id=step.id, part=n, parts=len(parts), late=p.late)
            for n, p in enumerate(parts, 1)
        ]
    return plan


def student_week(*chains: SeriesSpec, steps: list[StepSpec], **fields: object) -> Problem:
    """Sleep from 23:00 to 07:00, Work on weekdays from 9 to 18 (not draining, or it would use up the energy of those
    days by itself), and the limits people start with."""
    sleep = event(8, at(12, 6, 23), 480, priority=9, kind=Kind.RECURRING, rrule="FREQ=DAILY", title="Sleep")
    work = event(
        9, at(12, 7, 9), 540, priority=9, kind=Kind.RECURRING, rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        title="Work",
    )  # fmt: skip
    problem = asked(NOW, AMS, [sleep, work, *chains], steps, limits=Limits(2 * HOUR, 5 * HOUR, 15))
    return replace(problem, horizon=timedelta(days=21), **fields)  # type: ignore[arg-type]


def course(pk: int, position: int, hours: int, **fields: object) -> StepSpec:
    step = StepSpec(pk, pk // 10, position, duration_minutes=60 * hours, splittable=True, min_part_minutes=60)
    return replace(step, **fields)  # type: ignore[arg-type]


def mornings(first: int, last: int) -> list[datetime]:
    return [at(12, day, 7) for day in range(first, last + 1)]
