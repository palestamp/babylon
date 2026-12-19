"""The golden rules on random calendars: where today's solver differs from them, and that they can all be kept at once.

`FUZZ=10 ... test planner.tests.test_rules_fuzz` tries ten times as many. A seed always gives the same calendar, so a
failure can be looked at again: `golden.check(problem, solve(problem))` with the problem of that seed."""

import os
from collections import Counter
from dataclasses import replace
from datetime import timedelta

from django.test import SimpleTestCase

from planner.rules import golden
from planner.solver import Limits, Problem, solve

from .calendars import random_problem, student_problem
from .helpers import at
from .right_plans import right_plan
from .rule_cases import plan_with

TIMES = int(os.environ.get("FUZZ", "1"))
CROWDED, STUDENTS = 200 * TIMES, 25 * TIMES

# Where the solver doesn't do yet what the document says. When it learns to, take the rule away from here.
NOT_YET = {
    "days_are_light": "it fills a day up to the limit",
    "chains_compete": "it goes by priority, whatever the deadlines",
    "deadlines_are_met": "the same",
    "max_part_size": "only draining chains have one",
    "min_part_size": "what is left around something placed by hand can be shorter",
    "part_in_one_go": "parts kept by a step that doesn't fit aren't shown",
    "plans_all_it_can": "a step that doesn't fit whole is left out",
    "dependencies": "what you place by hand may go before a chain it depends on",
    "parts_never_overlap": "what you place by hand may overlap anything",
    "your_parts_stay": "a part you placed is cut when its step gets shorter",
    "your_intervals_stay": "an event is dropped when something more important takes all of its time",
    "intervals_never_overlap": "events may overlap",
    "inside_its_label": "a chain may take the time of a less important event",
    "rest": "the same, and then that event counts for less rest",
}


def like_the_document(problem: Problem) -> Problem:
    """With limits, and without what the document doesn't have: a freeze, and spreading work until a deadline."""
    hour = timedelta(hours=1)
    series = [replace(each, spread=False) for each in problem.series]
    return replace(problem, series=series, limits=Limits(2 * hour, 5 * hour, 15))


class SolverTests(SimpleTestCase):
    def test_the_solver_differs_only_where_we_know(self) -> None:
        """Crowded calendars that use every feature at once, with work that is finished or placed by hand."""
        checked: Counter[str] = Counter()
        broken: set[str] = set()
        for seed in range(CROWDED):
            problem = like_the_document(random_problem(seed))
            report = golden.check(problem, solve(problem))
            checked.update(report.checked)
            broken |= report.broken
            with self.subTest(seed=seed):
                self.assertEqual([str(b) for b in report.breaches if b.rule.name not in NOT_YET], [])
        self.assertEqual(NOT_YET.keys() - broken, set(), "the solver keeps these now")
        self.assertEqual([rule.name for rule in golden.rules if checked[rule.name] < 10], [])  # each had its say


class RightPlanTests(SimpleTestCase):
    def test_every_calendar_has_a_plan_that_keeps_all_rules(self) -> None:
        """If no plan can, the document contradicts itself (or `right_plan` isn't clever enough: look which)."""
        for seed in range(STUDENTS):
            problem = student_problem(seed)
            report = golden.check(problem, plan_with(problem, right_plan(problem)))
            with self.subTest(seed=seed):
                self.assertEqual([str(breach) for breach in report.breaches], [])

    def test_work_that_makes_way_doesnt_make_another_day_heavier(self) -> None:
        """Found by this fuzzing: one chain needs the whole weekend. A more urgent one could push its work from Saturday
        to Sunday, but then Sunday is heavier, and light days would send the urgent one back."""
        morning, evening = (7, 0), (18, 30)
        days = {
            1: [(7, *evening), (7, 21, 0), (8, *evening), (9, *evening)],
            2: [(10, *evening), (11, *evening), (14, *morning)],
            3: [(14, *evening), (15, *morning), (15, *evening)],
            4: [(7, *morning), (8, *morning), (9, *morning), (10, *morning)],
            5: [(11, *morning)],
            6: [(12, *morning), (12, 8, 15), (12, 9, 30), (12, 10, 45)],
            7: [(13, *morning)],
            8: [(13, 8, 15), (13, 9, 30)],
        }
        hours = {step: [at(12, *when) for when in begins] for step, begins in days.items()}
        problem = student_problem(226)
        report = golden.check(problem, plan_with(problem, hours))
        self.assertEqual([str(breach) for breach in report.breaches], [])
