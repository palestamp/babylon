"""The rulebook (`planner/rules/planner.rules`) against the solver, and the language it is written in.

`RANDOM_CALENDARS=4000 ... test planner.tests.test_rules` tries more calendars than the default."""

import os
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, time, timedelta
from io import StringIO
from textwrap import dedent
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase

from planner.rules import PLANNER_RULES, RuleError, compile_rulebook, planner_rules
from planner.rules.world import VOCABULARY, World
from planner.services.scheduler import stored_problem
from planner.solver import Event, Kind, Limits, PartPlan, PartSpec, Plan, Problem, SeriesSpec, StepSpec, solve

from .calendars import random_problem
from .helpers import AMS, NOW, FrozenClockMixin, at, make_chain, make_work
from .test_plan_golden import LIMITS, build, build_contest
from .test_plan_golden import NOW as GOLDEN_NOW

CALENDARS = int(os.environ.get("RANDOM_CALENDARS", "200"))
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
    problem = Problem(NOW, AMS, list(series), steps, horizon=timedelta(days=7))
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


def with_order(problem: Problem, *order: int) -> Case:
    plan = solve(problem)
    plan.order = list(order)
    return problem, plan


# --- a plan that breaks each rule


def late_for_nothing() -> Case:
    problem = ask(chain())
    plan = solve(problem)
    plan.late.append(10)
    return problem, plan


def a_low_chain_over_a_concert() -> Case:
    """What the solver really does when a late chain is served early with the chain it waits for: see
    `KnownBreachTests`."""
    evening = {"window_start": time(18), "window_end": time(20)}
    problem = ask(
        chain(1, priority=30, **evening),
        chain(2, priority=20, **evening),
        event(3, at(12, 7, 19), priority=10),
        chain(4, priority=1, deadline=at(12, 7, 20), **evening),
        dependencies=[(4, 2)],
    )
    return problem, solve(problem)


def a_skipped_step() -> Case:
    limits = Limits(block=HOUR)
    steps = [StepSpec(10, 1, 1, duration_minutes=120), StepSpec(11, 1, 2)]
    problem = ask(chain(draining=True), steps=steps, limits=limits)
    plan = solve(problem)
    plan.placements[11] = solve(ask(chain(), steps=steps[1:])).placements[11]
    return problem, plan


def cut_around_nothing() -> Case:
    steps = [StepSpec(10, 1, 1, duration_minutes=120, splittable=True)]
    meeting = event(2, at(12, 7, 8), priority=9)
    plan = solve(ask(chain(), meeting, steps=steps))  # 07:00-08:00 and 09:00-10:00
    plan.events = [e for e in plan.events if e.series_id == 1]
    plan.order = [1]
    return ask(chain(), steps=steps), plan


def overtaking() -> Case:
    steps = [StepSpec(10, 1, 1, duration_minutes=180), StepSpec(11, 1, 2), StepSpec(12, 1, 3)]
    problem = ask(chain(), steps=steps, parts=[pinned(12, at(12, 7, 9))])
    return with_part(problem, 11, at(12, 7, 7), no_room=False, late=False)


def frozen() -> Problem:
    stored = PartSpec(1, 10, 0, at(12, 7, 10), at(12, 7, 11))
    return ask(chain(), parts=[stored], limits=Limits(freeze=24 * HOUR))


DRAINING = chain(draining=True)
LONG = [StepSpec(10, 1, 1, duration_minutes=120)]
WAITING = ask(chain(1), chain(2, priority=9), dependencies=[(2, 1)])
DONE = PartSpec(1, 10, 0, at(12, 6, 10), at(12, 6, 11), done_at=at(12, 6, 11))
OVERLAP = ask(chain(priority=9, window_start=time(9)), event(2, at(12, 7, 9, 30)))
SPREAD = chain(deadline=at(12, 9), spread=True)

BREAKS: dict[str, Callable[[], Case]] = {
    "chains-wait": lambda: with_order(WAITING, 2, 1),
    "served-in-order": lambda: with_order(ask(chain(1), chain(2, priority=9)), 1, 2),
    "deadlines-before-priority": late_for_nothing,
    "events-outrank": a_low_chain_over_a_concert,
    "events-stay": lambda: with_event(ask(event(2, at(12, 7, 9))), 2, start=at(12, 7, 8)),
    "every-occurrence": lambda: with_events(ask(event(2, at(12, 7, 9))), lambda e: False),
    "overridden": lambda: with_event(ask(event(2, at(12, 7, 9))), 2, suppressed=True),
    "overridden-by-higher": a_low_chain_over_a_concert,
    "overlaps-reported": lambda: with_event(OVERLAP, 2, overlaps=()),
    "finished-is-history": lambda: with_part(
        ask(chain(), steps=[StepSpec(10, 1, 1, done_at=at(12, 6, 11))], parts=[DONE]), 10, at(12, 6, 12)
    ),
    "pins-stay": lambda: with_part(ask(chain(), parts=[pinned(10, at(12, 7, 9))]), 10, at(12, 7, 8)),
    "freeze": lambda: made_for(replace(frozen(), limits=Limits()), frozen()),
    "frozen-stays": lambda: with_part(frozen(), 10, at(12, 7, 9)),
    "from-now": lambda: with_part(ask(chain()), 10, at(12, 7, 6)),
    "not-before": lambda: made_for(ask(chain()), ask(chain(not_before=at(12, 7, 9)))),
    "weekdays": lambda: made_for(ask(chain()), ask(chain(allowed_weekdays="5"))),
    "window": lambda: made_for(ask(chain()), ask(chain(window_start=time(18)))),
    "free-time": lambda: with_part(ask(chain(), event(2, at(12, 7, 9), priority=9)), 10, at(12, 7, 9, 30)),
    "in-order": lambda: with_part(two_steps(), 11, at(12, 7, 7, 30)),
    "after-what-it-waits-for": lambda: made_for(replace(WAITING, dependencies=()), WAITING),
    "before-the-pin": lambda: with_part(two_steps(parts=[pinned(11, at(12, 7, 9))]), 10, at(12, 7, 10)),
    "no-overtaking": overtaking,
    "block-limit": lambda: made_for(ask(DRAINING, steps=LONG), ask(DRAINING, steps=LONG, limits=Limits(block=HOUR))),
    "daily-budget": lambda: made_for(ask(DRAINING, steps=LONG), ask(DRAINING, steps=LONG, limits=Limits(daily=HOUR))),
    "rest": lambda: made_for(
        ask(DRAINING, steps=[*LONG, StepSpec(11, 1, 2)]),
        ask(DRAINING, steps=[*LONG, StepSpec(11, 1, 2)], limits=Limits(rest_per_hour=15)),
    ),
    "spread": lambda: made_for(two_steps(), replace(two_steps(), series=[SPREAD])),
    "horizon": lambda: made_for(
        ask(chain(not_before=at(12, 10))), ask(chain(not_before=at(12, 10)), horizon=timedelta(days=1))
    ),
    "as-early-as-possible": lambda: with_part(ask(chain()), 10, at(12, 7, 8)),
    "cut-to-finish-sooner": cut_around_nothing,
    "cut-only-if-allowed": lambda: made_for(
        ask(chain(), event(2, at(12, 7, 8), priority=9), steps=[replace(LONG[0], splittable=True)]),
        ask(chain(), event(2, at(12, 7, 8), priority=9), steps=LONG),
    ),
    "all-of-the-work": lambda: made_for(ask(chain()), ask(chain(), steps=LONG)),
    "no-room": lambda: with_part(two_steps(parts=[pinned(11, at(12, 7, 9))]), 10, no_room=True, late=True),
    "fits-nowhere": lambda: made_for(ask(DRAINING, steps=LONG, limits=Limits(block=HOUR)), ask(DRAINING, steps=LONG)),
    "steps-not-skipped": a_skipped_step,
    "late": lambda: made_for(ask(chain()), ask(chain(deadline=at(12, 7, 7, 30)))),
    "late-steps": lambda: with_part(ask(chain()), 10, late=True),
    "shown": lambda: with_events(ask(chain()), lambda e: False),
    "explained": lambda: with_part(ask(chain()), 10, why=""),
}


class RulebookTests(SimpleTestCase):
    def test_the_solver_keeps_every_rule_on_random_calendars(self) -> None:
        cases: Counter[str] = Counter()
        for seed in range(CALENDARS):
            problem = random_problem(seed)
            report = planner_rules().check(problem, solve(problem))
            cases.update(report.cases)
            with self.subTest(seed=seed):
                self.assertEqual([str(breach) for breach in report.breaches], [])
        self.assertEqual([rule.name for rule in planner_rules().rules if cases[rule.name] < 5], [])  # each had its say

    def test_every_rule_catches_a_plan_that_breaks_it(self) -> None:
        for name, case in BREAKS.items():
            with self.subTest(rule=name):
                self.assertIn(name, planner_rules().check(*case()).broken)

    def test_the_order_of_priority_is_checked_too(self) -> None:
        """It isn't in a plan: it is what the solver ranks series by."""
        problem = ask(chain(1), chain(2, priority=9))
        plan = solve(problem)
        with patch("planner.rules.world.serving_order", lambda series, waits: series):
            self.assertIn("priority-first", planner_rules().check(problem, plan).broken)

    def test_every_rule_is_shown_to_have_teeth(self) -> None:
        self.assertEqual({rule.name for rule in planner_rules().rules}, {*BREAKS, "priority-first"})

    def test_a_ninth_part_is_one_too_many(self) -> None:
        """Random calendars never need that many."""
        calls = [event(pk, at(12, 7, 5 + pk, 30), 30, priority=9) for pk in range(2, 12)]  # free: every other half hour
        steps = [StepSpec(10, 1, 1, duration_minutes=9 * 30, splittable=True)]
        problem = ask(chain(window_end=time(17)), *calls, steps=steps, horizon=timedelta(days=1))
        with patch("planner.solver.search.MAX_PARTS", 9):
            plan = solve(problem)
        self.assertEqual(len(plan.placements[10].parts), 9)
        self.assertEqual(planner_rules().check(problem, plan).broken, {"cut-only-if-allowed"})

    def test_every_rule_says_where_it_comes_from(self) -> None:
        self.assertEqual([rule.name for rule in planner_rules().rules if rule.since is None or rule.pr is None], [])

    def test_a_breach_says_what_where_and_what_it_was_instead(self) -> None:
        report = planner_rules().check(*BREAKS["not-before"]())
        self.assertEqual(
            [str(breach) for breach in report.breaches],
            [
                "not-before: Chain 1, step 1, Mon 7 Dec 07:00-08:00: must p.start >= p.chain.not_before "
                "(p.start is Mon 7 Dec 07:00, p.chain.not_before is Mon 7 Dec 09:00)"
            ],
        )

    def test_a_rule_gives_way_to_what_it_yields_to(self) -> None:
        """Two steps in one day break the spread, but a day later the second would be late."""
        problem = replace(two_steps(), series=[chain(deadline=at(12, 8, 1), spread=True, window_start=time(7))])
        report = planner_rules().check(problem, solve(problem))
        self.assertEqual(report.breaches, [])
        self.assertEqual([breach.rule.name for breach in report.gave_way], ["spread"])


class KnownBreachTests(SimpleTestCase):
    """Where the solver does not do what the rules say. When one is fixed, its test here fails: turn it around."""

    def test_a_chain_served_early_with_what_it_waits_for_passes_an_event_that_outranks_it(self) -> None:
        report = planner_rules().check(*a_low_chain_over_a_concert())
        self.assertEqual(report.broken, {"events-outrank", "overridden-by-higher"})

    def test_a_draining_event_partly_overlapped_earns_rest_only_for_its_last_free_piece(self) -> None:
        problem = ask(
            chain(1, priority=9, draining=True, window_start=time(10)),
            event(2, at(12, 7, 9), 150, priority=5, draining=True),  # 09:00-11:30, under the chain from 10 to 11
            chain(3, priority=1, draining=True, not_before=at(12, 7, 9)),
            limits=Limits(rest_per_hour=60),
        )
        report = planner_rules().check(problem, solve(problem))
        self.assertEqual(report.broken, {"rest"})


class LanguageTests(SimpleTestCase):
    def check(self, clauses: str, problem: Problem | None = None) -> list[str]:
        """The breaches of one rule about each part of a one-step chain placed 07:00-08:00."""
        book = compile_rulebook(f'rule it "It." for part p {clauses}')
        problem = problem or ask(chain())
        return [str(breach) for breach in book.check(problem, solve(problem)).breaches]

    def test_values_and_arithmetic(self) -> None:
        for true in [
            "p.length = 60 min and p.length = 1 h",
            "p.end - p.start = p.length",
            "p.start + 1 h = p.end",
            "day(p.start) = day(p.end)",
            "p.start = at(day(now), 7:00)",
            "weekday(p.start) in p.chain.days",
            "p.length / 3 = 20 min and p.length / 40 min = 3 / 2",
            "ceil(p.length / 40 min) = 2",
            "round_up(p.length / 4 + 1 min) = 20 min",
            "2 + 3 * 4 = 14 and (2 + 3) * 4 = 20",
            "min(p.end, p.start) = p.start",
            "pick(p.late, 1, 2) = 2",
            "count(q in p.step.parts) = 1 and not some(q in p.step.parts where q.late)",
            "sum(q.length for q in p.earlier) = 0 min",
            "covered(p by block b where b = p) = p.length",
            "time_on(p, day(now)) = 1 h",
            "open_days(p.chain, day(now), midnight_after(day(now)) + 1 h) = 2",
            "p.late iff no",
            'p.why != ""',
        ]:
            with self.subTest(true):
                self.assertEqual(self.check(f"must {true}"), [])
                self.assertEqual(len(self.check(f"never {true}")), 1)

    def test_what_is_not_set_limits_nothing(self) -> None:
        unset = "p.chain.deadline"  # this chain has none
        self.assertEqual(self.check(f"must p.end <= {unset}"), [])
        self.assertEqual(self.check(f"never p.end > {unset}"), [])
        self.assertEqual(self.check(f"must p.end <= {unset} - 1 h"), [])
        self.assertEqual(self.check(f"when p.end <= {unset} never yes"), [])  # not surely so
        self.assertEqual(len(self.check(f"unless p.end <= {unset} never yes")), 1)
        self.assertEqual(len(self.check(f"must {unset} is not none")), 1)
        self.assertEqual(len(self.check(f"must p.end < min({unset}, now)")), 1)
        self.assertEqual(len(self.check(f"must p.end < {unset} else now")), 1)
        self.assertEqual(self.check(f"must p.end <= {unset} or no"), [])
        self.assertEqual(len(self.check(f"must p.end <= {unset} and no")), 1)

    def test_could_start_tries_every_guard(self) -> None:
        guard = 'guard window "Not before 9." for part p must p.start >= at(day(p.start), 9:00)'
        rule = 'rule it "It." for part p never could_start(p, from now, before at(day(now), {}), lasting 1 h)'
        problem = ask(chain(window_start=time(12)))
        for until, breaches in [("9:00", 0), ("9:05", 1)]:
            report = compile_rulebook(f"{guard} {rule.format(until)}").check(problem, solve(problem))
            self.assertEqual(len(report.breaches), breaches)

    def test_definitions(self) -> None:
        book = compile_rulebook(
            dedent("""
                define long(block b) = b.length > limits.block else 30 min   # a part is a block
                define both(part p) = long(p) and p.length < 2 h
                rule short "Short." for part p never both(p)
            """)
        )
        problem = ask(chain())
        self.assertEqual(book.check(problem, solve(problem)).broken, {"short"})

    def test_mistakes_are_found_when_it_is_read(self) -> None:
        for source, message in [
            ('rule a "A."\n must p.start', "line 2: nothing here is called p"),
            ('rule a "A." for part p\n must p.colour', "line 2: a part has no colour"),
            ('rule a "A." for part p must p.start', "line 1: expected a yes or no here, not a time"),
            ('rule a "A." for part p must p.start > 1 h', "line 1: '>' makes no sense between a time and a duration"),
            ('rule a "A." for part p must p.start + now = now', "'+' makes no sense between a time and a time"),
            ('rule a "A." for thing t must yes', "there are no things of type thing"),
            ('rule a "A." for part p, part p must yes', "p already is the name of something"),
            ('rule a "A." for p in now must yes', "expected a list after 'in', not a time"),
            ('rule a "A." for step s, part p in s.earlier must yes', "the list has things of type step, not part"),
            ('rule a "A." for part p', "expected 'must' or 'never', found the end of the rulebook"),
            ("rule a must yes", "expected the rule in one sentence, in quotes, found must"),
            ('rule a "A." since 2026-13-01 must yes', "2026-13-01 is not a date"),
            ('rule a "A." must 25:00 = 25:00', "25:00 is not a time of day"),
            ('rule a "A." must yes\nrule a "A." must yes', "line 2: there already is a rule a"),
            ('guard a "A." for step s must yes', "a guard is about where a part may go"),
            ('rule a "A." must day(1) = day(1)', "day takes a time, not a number"),
            ('rule a "A." must nothing(1) = 1', "there is no function or definition nothing"),
            ("define day(time t) = t", "day already means something"),
            ("define a(thing t) = 1", "there is no type thing"),
            ("define a(number n) = a(n)", "there is no function or definition a"),
            ('rule a "A. must yes', "a quote that is never closed"),
            ('rule a "A." must yes ; no', "unexpected ';'"),
        ]:
            with self.subTest(source), self.assertRaises(RuleError) as caught:
                compile_rulebook(source)
            self.assertIn(message, str(caught.exception))


class VocabularyTests(SimpleTestCase):
    def test_every_fact_is_there_and_is_what_it_says(self) -> None:
        """Over many calendars every fact is set somewhere, always with a value of its type."""
        plain: dict[str, type | tuple[type, ...]] = {
            "time": datetime, "duration": timedelta, "clock": time, "number": int, "flag": bool,
            "text": str, "weekdays": str,
        }  # fmt: skip
        never_set = {f"{kind}.{fact}" for kind, facts in VOCABULARY.items() for fact in facts}
        for seed in range(60):
            problem = random_problem(seed)
            world = World(problem, solve(problem))
            for kind, facts in VOCABULARY.items():
                things = [getattr(world, kind)] if kind in {"limits", "plan"} else world.all(kind)
                for thing in things:
                    for fact, type_ in facts.items():
                        value = getattr(thing, fact)
                        if value is None:
                            continue
                        never_set.discard(f"{kind}.{fact}")
                        wanted = list if type_.startswith("[") else plain.get(type_, object)
                        self.assertIsInstance(value, wanted, f"{kind}.{fact}")
        self.assertEqual(never_set, set())


class PurityTests(SimpleTestCase):
    def test_the_rules_only_know_the_solver(self) -> None:
        for path in PLANNER_RULES.parent.glob("*.py"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith(("from planner", "import planner", "from django", "import django")):
                    self.assertTrue(line.startswith("from planner.solver"), f"{path.name}: {line}")


class GoldenCalendarTests(TestCase):
    def test_the_golden_plans_keep_every_rule(self) -> None:
        for make in (build, build_contest):
            make()
            problem = replace(stored_problem(GOLDEN_NOW), limits=LIMITS)
            self.assertEqual([str(b) for b in planner_rules().check(problem, solve(problem)).breaches], [])


class CommandTests(FrozenClockMixin, TestCase):
    def test_it_lists_the_rules_and_how_the_stored_plan_keeps_them(self) -> None:
        make_work()
        make_chain(2)
        out = StringIO()
        call_command("planner_rules", stdout=out)
        self.assertIn("in-order: kept (2 checked)\n  No part begins before", out.getvalue())
        self.assertIn("rest: no case (0 checked)", out.getvalue())

    def test_it_fails_when_a_rule_is_broken(self) -> None:
        make_chain(1)
        strict = compile_rulebook('rule idle "No work." for part p never p.has_time')
        with (
            patch("planner.management.commands.planner_rules.planner_rules", lambda: strict),
            self.assertRaisesMessage(CommandError, "idle: Driving theory, step 1, Mon 7 Dec 18:00-19:00"),
        ):
            call_command("planner_rules", stdout=StringIO())
