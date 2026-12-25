"""The golden rules on random calendars: that the solver keeps them, and that they can all be kept at once.

`FUZZ=10 ... test planner.tests.test_rules_fuzz` tries ten times as many. A seed always gives the same calendar, so a
failure can be looked at again: `golden.check(problem, solve(problem))` with the problem of that seed."""

import os
from collections import Counter
from dataclasses import replace
from datetime import timedelta

from django.test import SimpleTestCase

from planner.rules import golden
from planner.rules.rulebook import Breach
from planner.rules.world import World
from planner.solver import Limits, Plan, Problem, solve

from .calendars import labelled, partly_done, random_problem, student_problem
from .helpers import at
from .right_plans import right_plan
from .rule_cases import plan_with

TIMES = int(os.environ.get("FUZZ", "1"))
CROWDED, STUDENTS = 200 * TIMES, 25 * TIMES

# Rules a plan can break only through what you entered: the planner leaves that as it is.
YOURS = {"dependencies", "parts_never_overlap", "intervals_never_overlap"}


def like_the_document(problem: Problem) -> Problem:
    """With limits, and without what the document doesn't have: a freeze, and spreading work until a deadline."""
    hour = timedelta(hours=1)
    series = [replace(each, spread=False) for each in problem.series]
    return replace(problem, series=series, limits=Limits(2 * hour, 5 * hour, 15))


def made_by_the_planner(problem: Problem, plan: Plan, breaches: list[Breach]) -> list[str]:
    """What is wrong with a plan, without what you did yourself: your events, and the parts you placed or finished."""
    yours = {str(part) for part in World(problem, plan).parts if part.by_hand or part.done}

    def is_yours(breach: Breach) -> bool:
        if breach.rule.name == "intervals_never_overlap":
            return True
        return breach.rule.name in YOURS and str(breach.thing) in yours

    return [str(b) for b in breaches if not is_yours(b)]


class SolverTests(SimpleTestCase):
    def test_crowded_calendars_keep_the_rules(self) -> None:
        """Calendars that use every feature at once, with work that is finished or placed by hand; and the same ones
        after only some of the next part was finished, and with labels."""
        checked: Counter[str] = Counter()
        broken: set[str] = set()
        for seed in [*range(CROWDED), 1912, 1946]:  # in the last ones time comes free for work without a place
            calendar = like_the_document(random_problem(seed))
            partly = partly_done(calendar, seed)
            kinds = {"as it was": calendar, "partly done": partly, "labelled": labelled(partly, seed)}
            for name, problem in kinds.items():
                plan = solve(problem)
                report = golden.check(problem, plan)
                checked.update(report.checked)
                broken |= report.broken
                with self.subTest(name, seed=seed):
                    self.assertEqual(made_by_the_planner(problem, plan, report.breaches), [])
        self.assertEqual(YOURS - broken, set(), "nothing you enter breaks these here")
        self.assertEqual([rule.name for rule in golden.rules if checked[rule.name] < 10], [])  # each had its say

    def test_student_calendars_keep_every_rule(self) -> None:
        """Full weeks with deadlines. In the last ones two parts would have to make way for one, and only one can."""
        for seed in [*range(STUDENTS), 68, 89, 249]:
            problem = student_problem(seed)
            with self.subTest(seed=seed):
                self.assertEqual([str(breach) for breach in golden.check(problem, solve(problem)).breaches], [])


class RightPlanTests(SimpleTestCase):
    def test_every_calendar_has_a_plan_that_keeps_all_rules(self) -> None:
        """If no plan can, the document contradicts itself (or `right_plan` isn't clever enough: look which)."""
        for seed in [*range(STUDENTS), 155]:  # energy alone can force another chain to make way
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
