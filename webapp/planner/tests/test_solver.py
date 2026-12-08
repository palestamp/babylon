"""The solver on its own: plain values in and out, no database."""

import ast
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from unittest import TestCase

from planner import solver
from planner.solver import Kind, Problem, SeriesSpec, StepSpec, solve

from .helpers import AMS, at

SOLVER = Path(solver.__file__).parent
NOW = at(12, 7, 7)  # Monday morning
WORK = SeriesSpec(
    1,
    "Work",
    Kind.RECURRING,
    priority=50,
    start=at(12, 7, 9),
    duration_minutes=540,
    rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
)


def evening_chain(pk: int, title: str, priority: int, **fields: Any) -> SeriesSpec:
    """A chain that may run 18:00-22:00 any day."""
    chain = SeriesSpec(pk, title, Kind.CHAIN, priority=priority, window_start=time(18), window_end=time(22))
    return replace(chain, **fields)


class SolverIsPureTests(TestCase):
    def test_the_solver_imports_neither_django_nor_the_models(self) -> None:
        offenders = []
        for path in SOLVER.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [("." * node.level) + (node.module or "")]
                else:
                    continue
                offenders += [
                    f"{path.name}: {name}"
                    for name in names
                    if name.split(".")[0] in {"django", "rest_framework"} or name.startswith("..") or "models" in name
                ]
        self.assertEqual(offenders, [])


class SolveTests(TestCase):
    def test_a_lower_priority_occurrence_is_suppressed(self) -> None:
        dentist = SeriesSpec(2, "Dentist", Kind.SINGLE, priority=10, start=at(12, 7, 10), duration_minutes=60)

        plan = solve(Problem(NOW, AMS, [WORK, dentist], horizon=timedelta(days=1)))

        event = next(e for e in plan.events if e.series_id == dentist.id)
        self.assertTrue(event.suppressed)
        self.assertEqual(event.why, "overridden by Work")

    def test_chain_steps_follow_each_other_in_the_window(self) -> None:
        chain = evening_chain(2, "Theory", 10)
        steps = [StepSpec(10 + n, chain.id, n, f"Step {n}", duration_minutes=150) for n in (1, 2)]

        plan = solve(Problem(NOW, AMS, [WORK, chain], steps))

        self.assertEqual(
            [(plan.placements[s.id].start, plan.placements[s.id].end) for s in steps],
            [(at(12, 7, 18), at(12, 7, 20, 30)), (at(12, 8, 18), at(12, 8, 20, 30))],
        )
        self.assertEqual(plan.placements[11].parts[0].why, "this chain's window opens at 18:00")
        self.assertEqual(
            plan.placements[12].parts[0].why, "the first free stretch of 150 min"
        )  # 20:30-22:00 is too short

    def test_a_splittable_step_fills_gaps_when_that_is_sooner(self) -> None:
        chain = evening_chain(2, "Essay", 10)
        dinner = SeriesSpec(3, "Dinner", Kind.SINGLE, priority=20, start=at(12, 7, 19), duration_minutes=60)
        step = StepSpec(10, chain.id, 1, "Draft", duration_minutes=120, splittable=True)

        plan = solve(Problem(NOW, AMS, [chain, dinner], [step]))

        self.assertEqual(
            [(p.start, p.end) for p in plan.placements[step.id].parts],
            [(at(12, 7, 18), at(12, 7, 19)), (at(12, 7, 20), at(12, 7, 21))],
        )

    def test_a_deadline_moves_a_chain_ahead_of_a_higher_priority(self) -> None:
        window = {"allowed_weekdays": "0"}
        high = evening_chain(2, "High", 10, **window)
        low = evening_chain(3, "Low", 1, deadline=at(12, 7, 22), **window)
        steps = [StepSpec(20, high.id, 1, duration_minutes=240), StepSpec(30, low.id, 1, duration_minutes=60)]

        plan = solve(Problem(NOW, AMS, [high, low], steps))

        self.assertEqual(plan.late, [])
        self.assertEqual(plan.placements[30].start, at(12, 7, 18))
        self.assertEqual(plan.placements[20].start, at(12, 14, 18))  # the next Monday

    def test_times_are_utc_or_local_alike(self) -> None:
        chain = evening_chain(2, "Theory", 10)
        step = StepSpec(10, chain.id, 1, duration_minutes=60)

        plan = solve(Problem(NOW.astimezone(UTC), AMS, [chain], [step]))

        self.assertEqual(plan.placements[step.id].start, datetime(2026, 12, 7, 17, tzinfo=UTC))
