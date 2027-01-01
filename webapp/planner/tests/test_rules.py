"""The golden rules (`planner/rules/golden.py`): that they say what `docs/golden-rules.md` says, that each one catches
a plan that breaks it, and that a right plan can keep them all. (`test_rules_fuzz` tries random calendars.)"""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, time, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase

import planner
from planner.models import Series
from planner.rules import Rulebook, golden, must
from planner.rules.golden import clash, piece
from planner.rules.rulebook import Checks
from planner.rules.world import Label, Part, Step, World
from planner.solver import Label as MadeLabel
from planner.solver import Limits, PartSpec, Placement, Problem, StepSpec, solve

from .helpers import NOW, FrozenClockMixin, at, hours, make_chain, make_work
from .rule_cases import (
    HOUR,
    Case,
    ask,
    chain,
    course,
    event,
    made_for,
    mornings,
    pinned,
    plan_with,
    student_week,
    two_steps,
    with_event,
    with_events,
    with_part,
)

HALF = timedelta(minutes=30)
DRAINING = chain(draining=True)
DRAINING_TODAY = chain(draining=True, deadline=at(12, 8))  # or it waits for a day without WORK
REST = Limits(rest_per_hour=15)
LONG = [StepSpec(10, 1, 1, duration_minutes=120)]
WAITING = ask(chain(1), chain(2, priority=9), dependencies=[(2, 1)])
DONE = PartSpec(1, 10, 0, at(12, 6, 10), at(12, 6, 11), done_at=at(12, 6, 11))
SPLIT = [StepSpec(10, 1, 1, duration_minutes=120, splittable=True)]
MEETING = event(2, at(12, 7, 7, 30), 30, priority=9)  # leaves half an hour before it
WORK = event(2, at(12, 7, 7), 180, priority=9, draining=True)  # 07:00-10:00


def without_parts(problem: Problem, step: int) -> Case:
    plan = solve(problem)
    plan.placements[step] = Placement(None, None)
    return problem, plan


def marked_late(problem: Problem) -> Case:
    plan = solve(problem)
    plan.placements[10] = replace(plan.placements[10], late=True)
    return problem, plan


BREAKS: dict[str, Callable[[], Case]] = {
    "time_is_labelled": lambda: made_for(*[ask(event(2, at(12, 7, 9), title=""))] * 2),
    "intervals_never_overlap": lambda: made_for(*[ask(event(2, at(12, 7, 9)), event(3, at(12, 7, 9, 30)))] * 2),
    "chain_is_a_sequence": lambda: made_for(*[ask(chain(), steps=[StepSpec(10, 1, 1), StepSpec(11, 1, 3)])] * 2),
    "parts_make_the_step": lambda: made_for(ask(chain()), ask(chain(), steps=LONG)),
    "max_part_size": lambda: made_for(ask(chain(), steps=LONG), ask(chain(), steps=LONG, limits=Limits(block=HOUR))),
    "min_part_size": lambda: made_for(
        ask(chain(), MEETING, steps=SPLIT), ask(chain(), MEETING, steps=[replace(SPLIT[0], min_part_minutes=60)])
    ),
    "short_step_is_one_part": lambda: made_for(
        ask(chain(), MEETING, steps=[replace(SPLIT[0], duration_minutes=60)]),
        ask(chain(), MEETING, steps=[replace(SPLIT[0], duration_minutes=60, min_part_minutes=90)]),
    ),
    "part_in_one_go": lambda: with_events(ask(chain()), lambda e: False),
    "steps_in_order": lambda: with_part(two_steps(), 11, at(12, 7, 7, 30)),
    "dependencies": lambda: made_for(replace(WAITING, dependencies=()), WAITING),
    "interleaving_is_allowed": lambda: with_part(
        ask(
            chain(1, priority=9),
            chain(2),
            steps=[StepSpec(10, 1, 1), StepSpec(11, 1, 2, not_before=at(12, 7, 12)), StepSpec(20, 2, 1)],
        ),
        20,
        at(12, 7, 15),
    ),
    "parts_never_overlap": lambda: with_part(ask(chain(1), chain(2)), 20, at(12, 7, 7, 30)),
    "not_in_the_past": lambda: with_part(ask(chain()), 10, at(12, 7, 6)),
    "min_start": lambda: made_for(ask(chain()), ask(chain(not_before=at(12, 7, 9)))),
    "inside_its_label": lambda: with_part(ask(chain(), WORK), 10, at(12, 7, 9, 30)),
    "deadlines_are_met": lambda: with_part(ask(chain(deadline=at(12, 7, 12))), 10, at(12, 7, 13), late=True),
    "days_are_light": lambda: with_part(replace(two_steps(), series=[DRAINING]), 11, at(12, 7, 12)),
    "as_soon_as_possible": lambda: with_part(ask(chain()), 10, at(12, 7, 8)),
    "late_work_hurries": lambda: with_part(ask(chain(deadline=at(12, 7, 7))), 10, at(12, 8, 7)),
    "chains_compete": lambda: made_for(
        ask(chain(1, priority=9), chain(2)), ask(chain(1, priority=9), chain(2, deadline=at(12, 9)))
    ),
    "draining_is_marked": lambda: made_for(
        *[ask(event(2, at(12, 7, 9), title="Work"), event(3, at(12, 8, 9), title="Work", draining=True))] * 2
    ),
    "energy_of_a_day": lambda: made_for(
        ask(DRAINING, steps=LONG), ask(DRAINING, steps=LONG, limits=Limits(daily=HOUR))
    ),
    "rest": lambda: with_part(replace(two_steps(limits=REST), series=[DRAINING]), 11, at(12, 7, 8)),
    "rest_is_capped": lambda: with_part(ask(DRAINING_TODAY, WORK, limits=REST), 10, at(12, 7, 10, 45)),
    "rest_is_free_for_the_rest": lambda: with_part(ask(chain(), WORK, limits=REST), 10, at(12, 7, 10, 30)),
    "your_intervals_stay": lambda: with_event(ask(event(2, at(12, 7, 9))), 2, start=at(12, 7, 8)),
    "your_parts_stay": lambda: with_part(ask(chain(), parts=[pinned(10, at(12, 7, 9))]), 10, at(12, 7, 8)),
    "rest_of_started_work": lambda: made_for(ask(chain(), parts=[DONE]), ask(chain(), steps=LONG, parts=[DONE])),
    "only_what_is_left_open": lambda: made_for(ask(chain()), ask(chain(), steps=[StepSpec(10, 1, 1, done_at=NOW)])),
    "no_place_before_what_you_placed": lambda: with_part(
        two_steps(parts=[pinned(11, at(12, 7, 9))]), 10, no_room=True, late=True
    ),
    "mistakes_dont_stop_the_plan": lambda: without_parts(
        ask(chain(deadline=at(12, 9)), steps=[StepSpec(10, 1, 1, deadline=at(12, 10))]), 10
    ),
    "plans_all_it_can": lambda: made_for(
        ask(DRAINING, steps=LONG, limits=Limits(block=HOUR)), ask(DRAINING, steps=LONG)
    ),
    "late_is_marked": lambda: made_for(ask(chain()), ask(chain(deadline=at(12, 7, 7, 30)))),
    "late_steps_are_marked": lambda: marked_late(ask(chain())),
}
QUESTIONS: dict[str, Problem] = {
    "chain_dates": ask(chain(deadline=at(12, 8), not_before=at(12, 9))),
    "step_dates": ask(chain(), steps=[StepSpec(10, 1, 1, deadline=at(12, 8), not_before=at(12, 9))]),
    "step_within_its_chain": ask(chain(deadline=at(12, 9)), steps=[StepSpec(10, 1, 1, deadline=at(12, 10))]),
    "prerequisite_has_a_deadline": replace(WAITING, series=[chain(1), chain(2, deadline=at(12, 9))]),
    "prerequisite_leaves_time": replace(
        WAITING, series=[chain(1, deadline=at(12, 9)), chain(2, deadline=at(12, 9, 0, 30))]
    ),
}


class JudgedPlans(SimpleTestCase):
    def assert_right(self, problem: Problem, hours: dict[int, list[datetime]]) -> None:
        report = golden.check(problem, plan_with(problem, hours))
        self.assertEqual([str(breach) for breach in [*report.breaches, *report.questions]], [])

    def assert_breaks(self, rule: str, problem: Problem, hours: dict[int, list[datetime]]) -> None:
        self.assertIn(rule, golden.check(problem, plan_with(problem, hours)).broken)


class RightPlanTests(JudgedPlans):
    """The rules pull in different directions (light days, but done soon); these plans keep them all."""

    def test_without_a_deadline_an_hour_a_day(self) -> None:
        problem = student_week(DRAINING, steps=[course(10, 1, 2), course(11, 2, 3)])
        self.assert_right(problem, {10: mornings(7, 8), 11: mornings(9, 11)})
        evening = at(12, 7, 18)
        self.assert_breaks("days_are_light", problem, {10: [at(12, 7, 7), evening], 11: mornings(8, 10)})
        self.assert_breaks("as_soon_as_possible", problem, {10: mornings(7, 8), 11: mornings(10, 12)})

    def test_a_deadline_makes_days_heavier_and_no_heavier_than_it_must(self) -> None:
        problem = student_week(chain(draining=True, deadline=at(12, 9, 23)), steps=[course(10, 1, 5)])
        monday, tuesday = [at(12, 7, 7), at(12, 7, 18)], [at(12, 8, 7), at(12, 8, 18)]
        self.assert_right(problem, {10: [*monday, *tuesday, at(12, 9, 7)]})
        self.assert_breaks("days_are_light", problem, {10: [*monday, at(12, 7, 19, 15), *tuesday]})
        self.assert_breaks("deadlines_are_met", problem, {10: mornings(7, 11)})

    def test_the_chain_with_the_deadline_goes_first_whatever_its_priority(self) -> None:
        urgent = chain(1, draining=True, deadline=at(12, 12), priority=1)
        problem = student_week(urgent, chain(2, draining=True, priority=9), steps=[course(10, 1, 3), course(20, 1, 2)])
        self.assert_right(problem, {10: mornings(7, 9), 20: mornings(10, 11)})
        self.assert_breaks("chains_compete", problem, {20: mornings(7, 8), 10: mornings(9, 11)})

    def test_without_deadlines_priority_decides(self) -> None:
        chains = chain(1, draining=True, priority=1), chain(2, draining=True, priority=9)
        problem = student_week(*chains, steps=[course(10, 1, 2), course(20, 1, 2)])
        self.assert_right(problem, {20: mornings(7, 8), 10: mornings(9, 10)})
        self.assert_breaks("chains_compete", problem, {10: mornings(7, 8), 20: mornings(9, 10)})

    def test_what_isnt_draining_can_be_done_while_you_rest(self) -> None:
        problem = student_week(DRAINING, chain(2), steps=[course(10, 1, 1), course(20, 1, 2)])
        self.assert_right(problem, {10: [at(12, 7, 7)], 20: [at(12, 7, 8), at(12, 7, 18)]})

    def test_a_chain_waits_for_the_one_it_depends_on(self) -> None:
        chains = chain(1, draining=True, deadline=at(12, 9)), chain(2, draining=True, deadline=at(12, 11))
        problem = student_week(*chains, steps=[course(10, 1, 2), course(20, 1, 2)], dependencies=[(2, 1)])
        self.assert_right(problem, {10: mornings(7, 8), 20: mornings(9, 10)})

    def test_a_started_chain_keeps_its_history_and_waits_for_its_prerequisite(self) -> None:
        done = replace(DONE, step_id=20)
        problem = replace(WAITING, steps=[StepSpec(10, 1, 1), course(20, 1, 2)], parts=[done])
        plan = solve(problem)
        history, remaining = plan.placements[20].parts
        self.assertTrue(history.done)
        self.assertEqual((history.start, history.end), (done.start, done.end))
        self.assertEqual(remaining.start, plan.placements[10].end)
        self.assertEqual(golden.check(problem, plan).breaches, [])

    def test_making_way_cannot_swap_steps_of_different_lengths(self) -> None:
        # The urgent hour could take 07:00 only if the other chain's first step
        # could move past its second. The last free hour cannot hold a two-hour step.
        for minutes in (60, 120):
            with self.subTest(minutes=minutes):
                steps = [StepSpec(10, 1, 1), StepSpec(11, 1, 2, duration_minutes=minutes), StepSpec(20, 2, 1)]
                other = chain(1, priority=9, label=hours(time(7), time(8 + minutes // 60)))
                morning = chain(2, label=hours(time(7), time(8)))
                other_first = ask(other, morning, steps=steps, horizon=25 * HOUR)
                urgent_first = ask(other, replace(morning, priority=10), steps=steps, horizon=25 * HOUR)
                report = golden.check(urgent_first, solve(other_first))
                self.assertEqual("chains_compete" in report.broken, minutes == 60)

    def test_the_chain_that_goes_first_leaves_another_its_only_day(self) -> None:
        """One can only use Saturday. The other is due earlier, but can as well take Sunday: so it does."""
        urgent = chain(1, draining=True, deadline=at(12, 14), not_before=at(12, 12))
        saturdays = chain(2, draining=True, deadline=at(12, 15), allowed_weekdays="5")
        problem = student_week(urgent, saturdays, steps=[course(10, 1, 1), course(20, 1, 1)])
        saturday, sunday = at(12, 12, 7), at(12, 13, 7)
        self.assert_right(problem, {10: [sunday], 20: [saturday]})
        self.assert_breaks("days_are_light", problem, {10: [saturday], 20: [at(12, 12, 8, 15)]})
        self.assert_breaks("deadlines_are_met", problem, {10: [saturday], 20: [at(12, 19, 7)]})

    def test_the_chain_that_goes_first_does_take_a_day_the_other_can_spare(self) -> None:
        urgent = chain(1, draining=True, deadline=at(12, 14), not_before=at(12, 12))
        other = chain(2, draining=True, deadline=at(12, 15), not_before=at(12, 12))
        problem = student_week(urgent, other, steps=[course(10, 1, 1), course(20, 1, 1)])
        saturday, sunday = at(12, 12, 7), at(12, 13, 7)
        self.assert_right(problem, {10: [saturday], 20: [sunday]})
        self.assert_breaks("chains_compete", problem, {10: [sunday], 20: [saturday]})

    def test_late_work_is_done_as_soon_as_possible(self) -> None:
        overdue = course(11, 2, 2, deadline=at(12, 7, 7))
        problem = student_week(DRAINING, steps=[course(10, 1, 1), overdue])
        self.assert_right(problem, {10: [at(12, 7, 7)], 11: [at(12, 7, 18), at(12, 7, 19, 15)]})
        self.assert_breaks("late_work_hurries", problem, {10: [at(12, 7, 7)], 11: mornings(8, 9)})

    def test_the_steps_before_late_work_hurry_too(self) -> None:
        overdue = course(11, 2, 1, deadline=at(12, 7, 7))
        problem = student_week(DRAINING, steps=[course(10, 1, 2), overdue])
        self.assert_right(problem, {10: [at(12, 7, 7), at(12, 7, 18)], 11: [at(12, 7, 19, 15)]})
        self.assert_breaks("late_work_hurries", problem, {10: mornings(7, 8), 11: [at(12, 8, 18)]})

    def test_what_is_late_anyway_makes_way_for_what_can_be_on_time(self) -> None:
        overdue, possible = chain(1, deadline=at(12, 7, 7, 30)), chain(2, deadline=at(12, 7, 8))
        problem = student_week(overdue, possible, steps=[course(10, 1, 1), course(20, 1, 1)])
        self.assert_right(problem, {10: [at(12, 7, 8)], 20: [at(12, 7, 7)]})
        self.assert_breaks("deadlines_are_met", problem, {10: [at(12, 7, 7)], 20: [at(12, 7, 8)]})

    def test_what_is_late_already_makes_way(self) -> None:
        overdue = chain(1, deadline=at(12, 7, 7, 15)), chain(2, deadline=at(12, 7, 7, 30))
        problem = student_week(*overdue, steps=[course(10, 1, 1), course(20, 1, 1)])
        self.assert_right(problem, {10: [at(12, 7, 7)], 20: [at(12, 7, 8)]})
        self.assert_breaks("chains_compete", problem, {20: [at(12, 7, 7)], 10: [at(12, 7, 8)]})

    def test_what_is_longer_than_a_part_may_be_makes_way(self) -> None:
        steps = [StepSpec(10, 1, 1, duration_minutes=30), StepSpec(20, 2, 1, duration_minutes=60)]
        the_other_first = solve(ask(chain(1), chain(2, priority=9), steps=steps))
        problem = ask(chain(1, priority=9), chain(2), steps=steps, limits=Limits(block=HALF))
        self.assertIn("chains_compete", golden.check(problem, the_other_first).broken)


class GoldenRuleTests(SimpleTestCase):
    def test_an_unplaced_remainder_can_fit_after_shortening_an_earlier_part(self) -> None:
        morning = chain(label=hours(time(7), time(8)))
        step = StepSpec(10, 1, 1, duration_minutes=150, splittable=True, min_part_minutes=50)
        problem = ask(morning, steps=[step], limits=Limits(block=2 * HOUR), horizon=3 * 24 * HOUR)
        # Reproduce the old plan independently of how the solver chooses to cut the step.
        stranded = plan_with(problem, {10: [NOW]})
        stranded.placements[10] = replace(stranded.placements[10], unplaceable=True)
        self.assertIn("plans_all_it_can", golden.check(problem, stranded).broken)
        self.assertEqual(golden.check(problem, solve(problem)).breaches, [])
        short = replace(problem, horizon=2 * 24 * HOUR)
        self.assertNotIn("plans_all_it_can", golden.check(short, stranded).broken)

    def test_a_short_first_gap_can_be_skipped_to_finish_the_step(self) -> None:
        morning = chain(label=hours(time(7), time(7, 55)))
        meeting = event(2, at(12, 7, 7, 50), 10)
        step = StepSpec(10, 1, 1, duration_minutes=110, splittable=True, min_part_minutes=50)
        problem = ask(morning, meeting, steps=[step], horizon=3 * 24 * HOUR)
        stranded = solve(replace(problem, steps=[replace(step, duration_minutes=50)]))
        stranded.placements[10] = replace(stranded.placements[10], unplaceable=True)
        self.assertIn("plans_all_it_can", golden.check(problem, stranded).broken)
        self.assertEqual(golden.check(problem, solve(problem)).breaches, [])

    def test_every_rule_catches_a_plan_that_breaks_it(self) -> None:
        for name, case in BREAKS.items():
            with self.subTest(rule=name):
                self.assertIn(name, golden.check(*case()).broken)

    def test_a_day_can_have_an_energy_of_its_own(self) -> None:
        usual = ask(DRAINING, steps=LONG)  # two hours on Monday
        monday = NOW.date()
        less = ask(DRAINING, steps=LONG, limits=Limits(days={monday: HOUR}))
        more = ask(DRAINING, steps=LONG, limits=Limits(daily=HOUR, days={monday: 3 * HOUR}))
        self.assertIn("energy_of_a_day", golden.check(*made_for(usual, less)).broken)
        self.assertNotIn("energy_of_a_day", golden.check(*made_for(usual, more)).broken)

    def test_a_deadline_is_missed_needlessly_when_work_that_goes_first_could_go_elsewhere(self) -> None:
        anywhere, morning = chain(1, deadline=at(12, 7, 11)), chain(2, deadline=at(12, 7, 12))
        problem = ask(anywhere, replace(morning, label=hours(time(7), time(8))))
        wrong = plan_with(problem, {10: [at(12, 7, 7)], 20: [at(12, 8, 7)]})
        right = plan_with(problem, {10: [at(12, 7, 8)], 20: [at(12, 7, 7)]})
        self.assertIn("deadlines_are_met", golden.check(problem, wrong).broken)
        self.assertEqual(golden.check(problem, right).broken, set())
        self.assertEqual(golden.check(problem, solve(problem)).broken, set())

    def test_labels_lie_over_each_other_and_take_no_time(self) -> None:
        """Work takes chains like any time, though it is draining; free time is all but Work; one hour has both."""
        work, reading = MadeLabel(1, "Work"), MadeLabel(2, "Reading")
        free = MadeLabel(3, "Free", all_time=True, outside=(work,))
        times = replace(WORK, label=work), event(3, at(12, 7, 9), 240, label=reading, title="Reading")
        project, essay, book = (
            chain(1, draining=True, label=work),
            chain(4, label=free),
            chain(5, label=reading),
        )
        problem = ask(*times, project, essay, book, limits=Limits(rest_per_hour=30, max_rest=HOUR))
        right = plan_with(problem, {10: [at(12, 7, 7)], 40: [at(12, 7, 10)], 50: [at(12, 7, 9)]})
        self.assertEqual(golden.check(problem, right).broken, set())
        self.assertEqual(golden.check(problem, solve(problem)).broken, set())
        outside = {
            "work after work": {10: [at(12, 7, 13)], 40: [at(12, 7, 10)], 50: [at(12, 7, 9)]},
            "free time in work": {10: [at(12, 7, 7)], 40: [at(12, 7, 8, 30)], 50: [at(12, 7, 9, 30)]},
            "reading before its time": {10: [at(12, 7, 7)], 40: [at(12, 7, 10)], 50: [at(12, 7, 8)]},
        }
        for name, placed in outside.items():
            with self.subTest(name):
                self.assertIn("inside_its_label", golden.check(problem, plan_with(problem, placed)).broken)

    def test_a_chain_without_a_label_has_the_default_one(self) -> None:
        given = chain(1, label=MadeLabel(1, "Work"))
        plain = chain(2, title="Plain")
        problem = ask(event(3, at(12, 7, 9), 60, label=MadeLabel(1, "Work")), given, plain)
        labels = {str(chain): chain.label.name for chain in World(problem, solve(problem)).chains}
        self.assertEqual(labels, {"Chain 1": "Work", "Plain": "default"})

    def test_the_time_you_gave_a_label_stays(self) -> None:
        problem = ask(event(2, at(12, 7, 9), label=MadeLabel(1, "Work")))
        checked, plan = with_event(problem, 2, start=at(12, 7, 8))
        self.assertIn("your_intervals_stay", golden.check(checked, plan).broken)

    def test_every_question_is_asked_and_doesnt_make_the_plan_wrong(self) -> None:
        for name, problem in QUESTIONS.items():
            with self.subTest(question=name):
                report = golden.check(problem, solve(problem))
                self.assertIn(name, {question.rule.name for question in report.questions})
                self.assertNotIn(name, report.broken)

    def test_a_chain_needs_a_label(self) -> None:
        """Today every chain is given one, so no plan can break this."""
        problem = ask(chain())
        with patch.object(World, "label_for", lambda world, chain: Label("")):
            self.assertIn("chain_has_a_label", golden.check(problem, solve(problem)).broken)

    def test_every_rule_is_shown_to_have_teeth(self) -> None:
        rules = {rule.name for rule in golden.rules}
        self.assertEqual(rules, {*BREAKS, *QUESTIONS, "chain_has_a_label"})

    def test_you_can_go_against_every_rule_that_isnt_strict(self) -> None:
        """The same wrong time, placed by you: only the strict rules still mind."""
        nine = at(12, 7, 9)
        for name, problem in {
            "min_start": ask(chain(not_before=at(12, 8)), parts=[pinned(10, nine)]),
            "inside_its_label": ask(chain(), event(2, nine), parts=[pinned(10, nine)]),
            "max_part_size": ask(chain(), steps=LONG, parts=[pinned(10, nine, 2)], limits=Limits(block=HOUR)),
            "energy_of_a_day": ask(DRAINING, steps=LONG, parts=[pinned(10, nine, 2)], limits=Limits(daily=HOUR)),
            "rest": ask(DRAINING, event(2, at(12, 7, 8), draining=True), parts=[pinned(10, nine)]),
        }.items():
            with self.subTest(name):
                self.assertEqual(golden.check(problem, solve(problem)).broken, set())
        for name, problem in {
            "parts_never_overlap": ask(chain(1), chain(2), parts=[pinned(10, nine), pinned(20, nine)]),
            "dependencies": replace(WAITING, parts=[pinned(10, at(12, 7, 12)), pinned(20, nine)]),
            "steps_in_order": two_steps(parts=[pinned(10, at(12, 7, 12)), pinned(11, nine)]),
        }.items():
            with self.subTest(name):
                self.assertIn(name, golden.check(problem, solve(problem)).broken)

    def test_finished_work_is_left_alone(self) -> None:
        problem = ask(chain(), steps=[StepSpec(10, 1, 1, done_at=at(12, 6, 11))], parts=[DONE])
        self.assertEqual(golden.check(problem, solve(problem)).broken, set())
        self.assertIn("your_parts_stay", golden.check(*with_part(problem, 10, at(12, 6, 12))).broken)

    def test_a_breach_says_where_the_part_could_be(self) -> None:
        breaches = golden.check(*BREAKS["as_soon_as_possible"]()).breaches
        self.assertEqual(
            [str(breach) for breach in breaches],
            [
                "as_soon_as_possible: Chain 1, step 1, Mon 7 Dec 08:00-09:00: could be done sooner "
                "(it could be Mon 7 Dec 07:00-08:00)"
            ],
        )

    def test_the_days_of_a_chain_narrow_its_label(self) -> None:
        problem = ask(chain(label=hours(time(18)), allowed_weekdays="01"), event(2, at(12, 7, 18), priority=9))
        world = World(problem, solve(problem))
        label = world.chains[0].label
        self.assertEqual(label.name, "18:00-00:00 on Mon, Tue")
        self.assertEqual(
            [interval.when() for interval in label.intervals],
            ["Mon 7 Dec 19:00-00:00", "Tue 8 Dec 18:00-00:00"],
        )


class DocumentTests(SimpleTestCase):
    def test_every_point_has_a_rule_and_every_rule_quotes_the_document(self) -> None:
        text = (Path(planner.__file__).parents[2] / "docs/golden-rules.md").read_text(encoding="utf-8")
        points = [" ".join(line[1:].split()) for line in text.splitlines() if re.match(r"\s*\*\s", line)]
        quotes = [(rule.name, quote) for rule in golden.rules for quote in rule.quotes]
        self.assertEqual([(n, q) for n, q in quotes if not any(q in point for point in points)], [])
        self.assertEqual([point for point in points if not any(quote in point for _, quote in quotes)], [])

    def test_what_is_strict_there_is_strict_here(self) -> None:
        strict = {rule.name for rule in golden.rules if rule.strict}
        self.assertEqual(strict, {"steps_in_order", "dependencies", "parts_never_overlap", "not_in_the_past"})


class RulebookTests(SimpleTestCase):
    def test_a_part_must_finish_within_the_horizon(self) -> None:
        problem = ask(chain(), horizon=HOUR)
        world = World(problem, solve(problem))
        starts = [p.start for p in golden.places(world, world.parts[0], world.now, world.horizon, HOUR)]
        self.assertEqual(starts, [world.now])

    def test_a_place_can_have_parts_make_way(self) -> None:
        book = Rulebook()

        @book.guard("Free.")
        def free(world: World, p: Part) -> Checks:
            for q in p.others:
                yield must(not p.overlaps(q), "overlaps", q)

        problem = ask(chain(1), chain(2))  # 07:00 and 08:00
        world = World(problem, solve(problem))
        first, second = world.parts
        soon = world.now + timedelta(minutes=5)
        self.assertIsNone(book.place(world, second, world.now, soon, HOUR))
        place = book.place(world, second, world.now, soon, HOUR, without=[first])
        self.assertEqual(place and place.when(), "Mon 7 Dec 07:00-08:00")
        self.assertIsNone(
            book.place(world, second, world.now, soon, HOUR, without=[first], where=lambda x: x.start > world.now)
        )

    def test_two_parts_that_clash_are_one_breach(self) -> None:
        nine = at(12, 7, 9)
        problem = ask(chain(1), chain(2), parts=[pinned(10, nine), pinned(20, nine)])
        breaches = golden.check(problem, solve(problem)).breaches
        self.assertEqual(
            [str(breach) for breach in breaches],
            [
                "parts_never_overlap: Chain 1, step 1, Mon 7 Dec 09:00-10:00: overlaps other work "
                "(Chain 2, step 1, Mon 7 Dec 09:00-10:00)"
            ],
        )

    def test_draining_parts_clash_without_rest_between_them_whichever_is_first(self) -> None:
        for minute, clashes in ((10, True), (15, False)):
            places = [pinned(10, at(12, 7, 9)), pinned(20, at(12, 7, 10, minute))]
            problem = ask(DRAINING, chain(2, draining=True), parts=places, limits=REST)
            a, b = World(problem, solve(problem)).parts
            with self.subTest(minute=minute):
                self.assertEqual((clash(a, b), clash(b, a)), (clashes, clashes))

    def test_a_part_of_twice_the_smallest_can_be_divided(self) -> None:
        for minutes, least in ((120, 60), (115, 115)):  # 55 minutes would be a crumb
            step = StepSpec(10, 1, 1, duration_minutes=minutes, splittable=True, min_part_minutes=60)
            problem = ask(chain(), steps=[step])
            [part] = World(problem, solve(problem)).parts
            with self.subTest(minutes=minutes):
                self.assertEqual(piece(part), timedelta(minutes=least))

    def test_a_rule_has_a_name_of_its_own_and_a_guard_is_about_parts(self) -> None:
        book = Rulebook()

        def rule(world: World, s: Step) -> Checks:
            yield must(s.done, "isn't done")

        book.rule("Once.")(rule)
        with self.assertRaisesMessage(ValueError, "there already is a rule rule"):
            book.rule("Twice.")(rule)
        with self.assertRaisesMessage(TypeError, "a guard is about where a part may be"):
            Rulebook().guard("Steps.")(rule)

    def test_the_rules_only_know_the_solver(self) -> None:
        for path in (Path(planner.__file__).parent / "rules").glob("*.py"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith(("from planner", "import planner", "from django", "import django")):
                    self.assertTrue(line.startswith("from planner.solver"), f"{path.name}: {line}")


class CommandTests(FrozenClockMixin, TestCase):
    def test_the_stored_plan_can_be_held_against_the_golden_rules(self) -> None:
        make_work()
        make_chain(1)
        for title in ("Gym", "Call"):  # yours to enter, and yours to resolve
            Series.objects.create(title=title, kind=Series.Kind.SINGLE, start=at(12, 7, 20), duration_minutes=60)
        out = StringIO()
        with self.assertRaisesMessage(CommandError, "intervals_never_overlap: Call, Mon 7 Dec 20:00-21:00"):
            call_command("planner_rules", stdout=out)
        self.assertRegex(
            out.getvalue(), r"steps_in_order \(strict\): kept \([1-9]\d* checked\)\n  It is a STRICT condition"
        )
        self.assertIn("intervals_never_overlap: BROKEN", out.getvalue())

    def test_questions_are_listed(self) -> None:
        series = make_chain(1, deadline=at(12, 9))
        series.steps.update(deadline=at(12, 10))
        out = StringIO()
        call_command("planner_rules", stdout=out)
        self.assertIn("To ask you:\n  step_within_its_chain: Driving theory, step 1", out.getvalue())
