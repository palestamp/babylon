"""The golden rules (`planner/rules/golden.rules`): that they say what `planner/how-it-works.md` says, that each one
catches a plan that breaks it, and that a right plan can keep them all. Today's solver doesn't yet."""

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
from planner.rules import GOLDEN_WORDS, RuleError, compile_rulebook, golden_rules
from planner.rules.world import Label, World
from planner.solver import Event, Kind, Limits, PartPlan, Placement, Plan, Problem, SeriesSpec, StepSpec, solve

from .calendars import random_problem
from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain, make_work
from .test_rules import (
    DONE,
    DRAINING,
    HOUR,
    LONG,
    WAITING,
    Case,
    ask,
    chain,
    event,
    made_for,
    pinned,
    two_steps,
    with_event,
    with_events,
    with_part,
)

HALF = timedelta(minutes=30)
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
    "time-is-labelled": lambda: made_for(*[ask(event(2, at(12, 7, 9), title=""))] * 2),
    "intervals-never-overlap": lambda: made_for(*[ask(event(2, at(12, 7, 9)), event(3, at(12, 7, 9, 30)))] * 2),
    "chain-is-a-sequence": lambda: made_for(*[ask(chain(), steps=[StepSpec(10, 1, 1), StepSpec(11, 1, 3)])] * 2),
    "parts-make-the-step": lambda: made_for(ask(chain()), ask(chain(), steps=LONG)),
    "max-part-size": lambda: made_for(ask(chain(), steps=LONG), ask(chain(), steps=LONG, limits=Limits(block=HOUR))),
    "min-part-size": lambda: made_for(
        ask(chain(), MEETING, steps=SPLIT), ask(chain(), MEETING, steps=[replace(SPLIT[0], min_part_minutes=60)])
    ),
    "short-step-is-one-part": lambda: made_for(
        ask(chain(), MEETING, steps=[replace(SPLIT[0], duration_minutes=60)]),
        ask(chain(), MEETING, steps=[replace(SPLIT[0], duration_minutes=60, min_part_minutes=90)]),
    ),
    "part-in-one-go": lambda: with_events(ask(chain()), lambda e: False),
    "steps-in-order": lambda: with_part(two_steps(), 11, at(12, 7, 7, 30)),
    "dependencies": lambda: made_for(replace(WAITING, dependencies=()), WAITING),
    "interleaving-is-allowed": lambda: with_part(
        ask(
            chain(1, priority=9),
            chain(2),
            steps=[StepSpec(10, 1, 1), StepSpec(11, 1, 2, not_before=at(12, 7, 12)), StepSpec(20, 2, 1)],
        ),
        20,
        at(12, 7, 15),
    ),
    "parts-never-overlap": lambda: with_part(ask(chain(1), chain(2)), 20, at(12, 7, 7, 30)),
    "not-in-the-past": lambda: with_part(ask(chain()), 10, at(12, 7, 6)),
    "min-start": lambda: made_for(ask(chain()), ask(chain(not_before=at(12, 7, 9)))),
    "inside-its-label": lambda: with_part(ask(chain(), WORK), 10, at(12, 7, 9, 30)),
    "deadlines-are-met": lambda: with_part(ask(chain(deadline=at(12, 7, 12))), 10, at(12, 7, 13), late=True),
    "days-are-light": lambda: made_for(*[replace(two_steps(), series=[DRAINING])] * 2),
    "as-soon-as-possible": lambda: with_part(ask(chain()), 10, at(12, 7, 8)),
    "chains-compete": lambda: made_for(*[ask(chain(1, priority=9), chain(2, deadline=at(12, 9)))] * 2),
    "draining-is-marked": lambda: made_for(
        *[ask(event(2, at(12, 7, 9), title="Work"), event(3, at(12, 8, 9), title="Work", draining=True))] * 2
    ),
    "energy-of-a-day": lambda: made_for(
        ask(DRAINING, steps=LONG), ask(DRAINING, steps=LONG, limits=Limits(daily=HOUR))
    ),
    "rest": lambda: made_for(*[replace(two_steps(), series=[DRAINING])] * 2),
    "rest-is-capped": lambda: with_part(ask(DRAINING, WORK), 10, at(12, 7, 10, 45)),
    "rest-is-free-for-the-rest": lambda: with_part(ask(chain(), WORK), 10, at(12, 7, 10, 30)),
    "your-intervals-stay": lambda: with_event(ask(event(2, at(12, 7, 9))), 2, start=at(12, 7, 8)),
    "your-parts-stay": lambda: with_part(ask(chain(), parts=[pinned(10, at(12, 7, 9))]), 10, at(12, 7, 8)),
    "only-what-is-left-open": lambda: made_for(ask(chain()), ask(chain(), steps=[StepSpec(10, 1, 1, done_at=NOW)])),
    "no-place-before-what-you-placed": lambda: with_part(
        two_steps(parts=[pinned(11, at(12, 7, 9))]), 10, no_room=True, late=True
    ),
    "mistakes-dont-stop-the-plan": lambda: without_parts(
        ask(chain(deadline=at(12, 9)), steps=[StepSpec(10, 1, 1, deadline=at(12, 10))]), 10
    ),
    "plans-all-it-can": lambda: made_for(
        ask(DRAINING, steps=LONG, limits=Limits(block=HOUR)), ask(DRAINING, steps=LONG)
    ),
    "late-is-marked": lambda: made_for(ask(chain()), ask(chain(deadline=at(12, 7, 7, 30)))),
    "late-steps-are-marked": lambda: marked_late(ask(chain())),
}
QUESTIONS: dict[str, Problem] = {
    "chain-dates": ask(chain(deadline=at(12, 8), not_before=at(12, 9))),
    "step-dates": ask(chain(), steps=[StepSpec(10, 1, 1, deadline=at(12, 8), not_before=at(12, 9))]),
    "step-within-its-chain": ask(chain(deadline=at(12, 9)), steps=[StepSpec(10, 1, 1, deadline=at(12, 10))]),
    "prerequisite-has-a-deadline": replace(WAITING, series=[chain(1), chain(2, deadline=at(12, 9))]),
    "prerequisite-leaves-time": replace(
        WAITING, series=[chain(1, deadline=at(12, 9)), chain(2, deadline=at(12, 9, 0, 30))]
    ),
}


# --- plans that are right


def plan_with(problem: Problem, hours: dict[int, list[datetime]]) -> Plan:
    """A plan with these hours of work for each step, whatever the solver would do."""
    plan = solve(replace(problem, series=[s for s in problem.series if not s.is_chain], steps=[], dependencies=()))
    plan.order = [series.id for series in problem.series]
    due = {series.id: series.deadline for series in problem.series}
    for step in problem.steps:
        until = min((d for d in (step.deadline, due[step.series_id]) if d is not None), default=None)
        parts = tuple(
            PartPlan(start, start + HOUR, why="by the rules", late=until is not None and start + HOUR > until)
            for start in hours[step.id]
        )
        late = any(part.late for part in parts)
        plan.placements[step.id] = Placement(parts[0].start, parts[-1].end, parts=parts, late=late)
        plan.late += [step.id] if late else []
        plan.events += [
            Event(step.series_id, p.start, p.end, step_id=step.id, part=n, parts=len(parts), late=p.late)
            for n, p in enumerate(parts, 1)
        ]
    return plan


def student_week(*chains: SeriesSpec, steps: list[StepSpec], **fields: object) -> Problem:
    """Sleep from 23:00 to 07:00, Work (draining) on weekdays from 9 to 18, and the limits people start with."""
    sleep = event(8, at(12, 6, 23), 480, priority=9, kind=Kind.RECURRING, rrule="FREQ=DAILY", title="Sleep")
    work = event(
        9, at(12, 7, 9), 540, priority=9, kind=Kind.RECURRING, rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        title="Work", draining=True,
    )  # fmt: skip
    problem = Problem(NOW, AMS, [sleep, work, *chains], steps, limits=Limits(2 * HOUR, 5 * HOUR, 15))
    return replace(problem, horizon=timedelta(days=21), **fields)  # type: ignore[arg-type]


def course(pk: int, position: int, hours: int, **fields: object) -> StepSpec:
    step = StepSpec(pk, pk // 10, position, duration_minutes=60 * hours, splittable=True, min_part_minutes=60)
    return replace(step, **fields)  # type: ignore[arg-type]


def mornings(first: int, last: int) -> list[datetime]:
    return [at(12, day, 7) for day in range(first, last + 1)]


class JudgedPlans(SimpleTestCase):
    def assert_right(self, problem: Problem, hours: dict[int, list[datetime]]) -> None:
        report = golden_rules().check(problem, plan_with(problem, hours))
        self.assertEqual([str(breach) for breach in [*report.breaches, *report.questions]], [])

    def assert_breaks(self, rule: str, problem: Problem, hours: dict[int, list[datetime]]) -> None:
        self.assertIn(rule, golden_rules().check(problem, plan_with(problem, hours)).broken)


class RightPlanTests(JudgedPlans):
    """The rules pull in different directions (light days, but done soon); these plans keep them all."""

    def test_without_a_deadline_an_hour_a_day(self) -> None:
        problem = student_week(DRAINING, steps=[course(10, 1, 2), course(11, 2, 3)])
        self.assert_right(problem, {10: mornings(7, 8), 11: mornings(9, 11)})
        evening = at(12, 7, 18, 30)
        self.assert_breaks("days-are-light", problem, {10: [at(12, 7, 7), evening], 11: mornings(8, 10)})
        self.assert_breaks("as-soon-as-possible", problem, {10: mornings(7, 8), 11: mornings(10, 12)})

    def test_a_deadline_makes_days_heavier_and_no_heavier_than_it_must(self) -> None:
        problem = student_week(chain(draining=True, deadline=at(12, 9, 23)), steps=[course(10, 1, 5)])
        monday, tuesday = [at(12, 7, 7), at(12, 7, 18, 30)], [at(12, 8, 7), at(12, 8, 18, 30)]
        self.assert_right(problem, {10: [*monday, *tuesday, at(12, 9, 7)]})
        self.assert_breaks("days-are-light", problem, {10: [*monday, at(12, 7, 19, 45), *tuesday]})
        self.assert_breaks("deadlines-are-met", problem, {10: mornings(7, 11)})

    def test_the_chain_with_the_deadline_goes_first_whatever_its_priority(self) -> None:
        urgent = chain(1, draining=True, deadline=at(12, 12), priority=1)
        problem = student_week(urgent, chain(2, draining=True, priority=9), steps=[course(10, 1, 3), course(20, 1, 2)])
        self.assert_right(problem, {10: mornings(7, 9), 20: mornings(10, 11)})
        self.assert_breaks("chains-compete", problem, {20: mornings(7, 8), 10: mornings(9, 11)})

    def test_without_deadlines_priority_decides(self) -> None:
        chains = chain(1, draining=True, priority=1), chain(2, draining=True, priority=9)
        problem = student_week(*chains, steps=[course(10, 1, 2), course(20, 1, 2)])
        self.assert_right(problem, {20: mornings(7, 8), 10: mornings(9, 10)})
        self.assert_breaks("chains-compete", problem, {10: mornings(7, 8), 20: mornings(9, 10)})

    def test_what_isnt_draining_can_be_done_while_you_rest(self) -> None:
        problem = student_week(DRAINING, chain(2), steps=[course(10, 1, 1), course(20, 1, 2)])
        self.assert_right(problem, {10: [at(12, 7, 7)], 20: [at(12, 7, 8), at(12, 7, 18)]})

    def test_a_chain_waits_for_the_one_it_depends_on(self) -> None:
        chains = chain(1, draining=True, deadline=at(12, 9)), chain(2, draining=True, deadline=at(12, 11))
        problem = student_week(*chains, steps=[course(10, 1, 2), course(20, 1, 2)], dependencies=[(2, 1)])
        self.assert_right(problem, {10: mornings(7, 8), 20: mornings(9, 10)})

    def test_the_chain_that_goes_first_leaves_another_its_only_day(self) -> None:
        """One can only use Saturday. The other is due earlier, but can as well take Sunday: so it does."""
        urgent = chain(1, draining=True, deadline=at(12, 14), not_before=at(12, 12))
        saturdays = chain(2, draining=True, deadline=at(12, 15), allowed_weekdays="5")
        problem = student_week(urgent, saturdays, steps=[course(10, 1, 1), course(20, 1, 1)])
        saturday, sunday = at(12, 12, 7), at(12, 13, 7)
        self.assert_right(problem, {10: [sunday], 20: [saturday]})
        self.assert_breaks("days-are-light", problem, {10: [saturday], 20: [at(12, 12, 8, 15)]})
        self.assert_breaks("deadlines-are-met", problem, {10: [saturday], 20: [at(12, 19, 7)]})

    def test_the_chain_that_goes_first_does_take_a_day_the_other_can_spare(self) -> None:
        urgent = chain(1, draining=True, deadline=at(12, 14), not_before=at(12, 12))
        other = chain(2, draining=True, deadline=at(12, 15), not_before=at(12, 12))
        problem = student_week(urgent, other, steps=[course(10, 1, 1), course(20, 1, 1)])
        saturday, sunday = at(12, 12, 7), at(12, 13, 7)
        self.assert_right(problem, {10: [saturday], 20: [sunday]})
        self.assert_breaks("chains-compete", problem, {10: [sunday], 20: [saturday]})

    def test_what_is_late_already_makes_way(self) -> None:
        overdue = chain(1, deadline=at(12, 7, 7, 15)), chain(2, deadline=at(12, 7, 7, 30))
        problem = student_week(*overdue, steps=[course(10, 1, 1), course(20, 1, 1)])
        self.assert_right(problem, {10: [at(12, 7, 7)], 20: [at(12, 7, 8)]})
        self.assert_breaks("chains-compete", problem, {20: [at(12, 7, 7)], 10: [at(12, 7, 8)]})

    def test_what_is_longer_than_a_part_may_be_makes_way(self) -> None:
        steps = [StepSpec(10, 1, 1, duration_minutes=30), StepSpec(20, 2, 1, duration_minutes=60)]
        the_other_first = solve(ask(chain(1), chain(2, priority=9), steps=steps))
        problem = ask(chain(1, priority=9), chain(2), steps=steps, limits=Limits(block=HALF))
        self.assertIn("chains-compete", golden_rules().check(problem, the_other_first).broken)


class GoldenRuleTests(SimpleTestCase):
    def test_every_rule_catches_a_plan_that_breaks_it(self) -> None:
        for name, case in BREAKS.items():
            with self.subTest(rule=name):
                self.assertIn(name, golden_rules().check(*case()).broken)

    def test_every_question_is_asked_and_doesnt_make_the_plan_wrong(self) -> None:
        for name, problem in QUESTIONS.items():
            with self.subTest(question=name):
                report = golden_rules().check(problem, solve(problem))
                self.assertIn(name, {question.rule.name for question in report.questions})
                self.assertNotIn(name, report.broken)

    def test_a_chain_needs_a_label(self) -> None:
        """Today every chain is given one, so no plan can break this."""
        problem = ask(chain())
        with patch.object(World, "label_for", lambda world, chain: Label("")):
            self.assertIn("chain-has-a-label", golden_rules().check(problem, solve(problem)).broken)

    def test_every_rule_is_shown_to_have_teeth(self) -> None:
        rules = {rule.name for rule in golden_rules().rules}
        self.assertEqual(rules, {*BREAKS, *QUESTIONS, "chain-has-a-label"})

    def test_you_can_go_against_every_rule_that_isnt_strict(self) -> None:
        """The same wrong time, placed by you: only the strict rules still mind."""
        nine = at(12, 7, 9)
        for name, problem in {
            "min-start": ask(chain(not_before=at(12, 8)), parts=[pinned(10, nine)]),
            "inside-its-label": ask(chain(), event(2, nine), parts=[pinned(10, nine)]),
            "max-part-size": ask(chain(), steps=LONG, parts=[pinned(10, nine, 2)], limits=Limits(block=HOUR)),
            "energy-of-a-day": ask(DRAINING, steps=LONG, parts=[pinned(10, nine, 2)], limits=Limits(daily=HOUR)),
            "rest": ask(DRAINING, event(2, at(12, 7, 8), draining=True), parts=[pinned(10, nine)]),
        }.items():
            with self.subTest(name):
                self.assertEqual(golden_rules().check(problem, solve(problem)).broken, set())
        for name, problem in {
            "parts-never-overlap": ask(chain(1), chain(2), parts=[pinned(10, nine), pinned(20, nine)]),
            "dependencies": replace(WAITING, parts=[pinned(10, at(12, 7, 12)), pinned(20, nine)]),
            "steps-in-order": two_steps(parts=[pinned(10, at(12, 7, 12)), pinned(11, nine)]),
        }.items():
            with self.subTest(name):
                self.assertIn(name, golden_rules().check(problem, solve(problem)).broken)

    def test_finished_work_is_left_alone(self) -> None:
        problem = ask(chain(), steps=[StepSpec(10, 1, 1, done_at=at(12, 6, 11))], parts=[DONE])
        self.assertEqual(golden_rules().check(problem, solve(problem)).broken, set())
        self.assertIn("your-parts-stay", golden_rules().check(*with_part(problem, 10, at(12, 6, 12))).broken)

    def test_a_breach_says_where_the_part_could_be(self) -> None:
        breaches = golden_rules().check(*BREAKS["as-soon-as-possible"]()).breaches
        self.assertEqual(
            [str(breach) for breach in breaches],
            [
                "as-soon-as-possible: Chain 1, step 1, Mon 7 Dec 08:00-09:00: never could_be_sooner(p) "
                "(it could be Mon 7 Dec 07:00-08:00)"
            ],
        )

    def test_chain_hours_are_a_label_of_their_own(self) -> None:
        problem = ask(chain(window_start=time(18), allowed_weekdays="01"), event(2, at(12, 7, 18), priority=9))
        world = World(problem, solve(problem))
        label = world.chains[0].label
        self.assertEqual(label.name, "free time on Mon, Tue 18:00-00:00")
        self.assertEqual(
            [interval.when() for interval in label.intervals],
            ["Mon 7 Dec 19:00-00:00", "Tue 8 Dec 18:00-00:00", "Mon 14 Dec 18:00-00:00"],
        )


class DocumentTests(SimpleTestCase):
    def test_every_point_has_a_rule_and_every_rule_quotes_the_document(self) -> None:
        text = (Path(planner.__file__).parent / "how-it-works.md").read_text(encoding="utf-8")
        points = [" ".join(line[1:].split()) for line in text.splitlines() if re.match(r"\s*\*\s", line)]
        quotes = [(rule.name, quote) for rule in golden_rules().rules for quote in rule.sentences]
        self.assertEqual([(n, q) for n, q in quotes if not any(q in point for point in points)], [])
        self.assertEqual([point for point in points if not any(quote in point for _, quote in quotes)], [])

    def test_what_is_strict_there_is_strict_here(self) -> None:
        strict = {rule.name for rule in golden_rules().rules if rule.strict}
        self.assertEqual(strict, {"steps-in-order", "dependencies", "parts-never-overlap", "not-in-the-past"})
        for rule in golden_rules().rules:
            self.assertIsNone(rule.yields_to, rule.name)  # constraints come first: none gives way

    def test_no_word_is_about_how_the_solver_works(self) -> None:
        words = {fact for facts in GOLDEN_WORDS.things.values() for fact in facts} | set(GOLDEN_WORDS.globals)
        self.assertEqual(words & {"standing", "rank", "turn", "batch", "frozen", "fixed", "why", "by_priority"}, set())
        with self.assertRaisesMessage(RuleError, "a chain has no standing"):
            compile_rulebook('rule a "A." for chain c must c.standing = 1', GOLDEN_WORDS)

    def test_every_word_is_a_fact(self) -> None:
        for seed in range(20):
            problem = random_problem(seed)
            world = World(problem, solve(problem))
            for kind, facts in GOLDEN_WORDS.things.items():
                for thing in [world.limits] if kind == "limits" else world.all(kind):
                    for fact in facts:
                        getattr(thing, fact)


class LanguageTests(SimpleTestCase):
    def test_a_place_can_have_parts_make_way(self) -> None:
        guard = 'guard free "Free." for part p, q in p.others never p overlaps q'
        place = "some(place x for p, from now, before now + 5 min, lasting 1 h"
        problem = ask(chain(1), chain(2))  # 07:00 and 08:00
        for rest, found in [
            ("", {10}),
            (", without part q where q.chain.priority = 5", {10, 20}),
            (", without part q where q.chain.priority = 5, where x.start > now", set()),
            (", where x.start = now", {10}),
        ]:
            book = compile_rulebook(f'{guard} rule it "It." for part p never {place}{rest})', GOLDEN_WORDS)
            report = book.check(problem, solve(problem))
            self.assertEqual(len(report.breaches), len(found), rest)

    def test_mistakes(self) -> None:
        place = "some(place {} for p, from now, before now, lasting 1 h{})"
        for source, message in [
            ('strict rule a "A." must yes yields to yes', "a strict rule yields to nothing"),
            ('strict question a "A." must yes', "expected 'rule' or 'guard', found question"),
            (f'rule a "A." for part p never {place.format("p", "")}', "p already is the name of something"),
            (f'rule a "A." for part p never {place.format("x", ", without step s")}', "only parts make way"),
            (f'rule a "A." for part p never {place.format("x", ", p.late")}', "expected 'where'"),
            ('rule a "A." for chain p never some(place x for p, from now, before now, lasting 1 h)', "not a chain"),
        ]:
            with self.subTest(source), self.assertRaises(RuleError) as caught:
                compile_rulebook(source, GOLDEN_WORDS)
            self.assertIn(message, str(caught.exception))


class CommandTests(FrozenClockMixin, TestCase):
    def test_the_stored_plan_can_be_held_against_the_golden_rules(self) -> None:
        make_work()
        make_chain(2, draining=True)  # both on Monday evening
        out = StringIO()
        with self.assertRaisesMessage(CommandError, "days-are-light: Driving theory, step 2, Mon 7 Dec"):
            call_command("planner_rules", "--golden", stdout=out)
        self.assertIn("steps-in-order (strict): kept (2 checked)\n  It is a STRICT condition", out.getvalue())
        self.assertIn("days-are-light: BROKEN", out.getvalue())

    def test_questions_are_listed(self) -> None:
        series = make_chain(1, deadline=at(12, 9))
        series.steps.update(deadline=at(12, 10))
        out = StringIO()
        call_command("planner_rules", "--golden", stdout=out)
        self.assertIn("To ask you:\n  step-within-its-chain: Driving theory, step 1", out.getvalue())
