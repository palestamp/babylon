"""A step that can be cut to fit its gaps is: against every way to cut it, on calendars small enough to try them all."""

import random
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import time, timedelta
from unittest.mock import patch

from django.test import SimpleTestCase

from planner.rules import golden
from planner.solver import Limits, Plan, Problem, StepSpec, solve
from planner.solver.cuts import Cut, choose
from planner.solver.grid import Calendar

from .helpers import at
from .rule_cases import ask, chain, event, plan_with

OPEN = 120  # minutes a day: 07:00-09:00
EVENING = 240  # 18:00-22:00
SLOT = 5
CALENDARS = 600


def mornings_of(gaps: Sequence[int], work: int, smallest: int, longest: int, due_after: int | None = None) -> Problem:
    """One step, and a morning a day with only its first `gap` minutes free. It is due when `due_after` days are over."""
    deadline = None if due_after is None else at(12, 7 + due_after, 7)
    meetings = [
        event(2 + n, at(12, 7 + n, 7 + gap // 60, gap % 60), OPEN - gap) for n, gap in enumerate(gaps) if gap < OPEN
    ]
    return ask(
        chain(window_start=time(7), window_end=time(9), deadline=deadline),
        *meetings,
        steps=[StepSpec(10, 1, 1, duration_minutes=work, splittable=True, min_part_minutes=smallest)],
        limits=Limits(block=timedelta(minutes=longest)),
        horizon=timedelta(days=len(gaps)),
    )


def can_be_cut(gaps: Sequence[int], work: int, smallest: int, longest: int) -> bool:
    """Whether some parts of `smallest` to `longest` minutes fill exactly this much work: all totals, gap by gap."""
    totals = {0}
    for gap in gaps:
        here = {0}
        for count in range(1, gap // smallest + 1):
            here.update(range(count * smallest, min(gap, count * longest) + 1, SLOT))
        totals = {total + more for total in totals for more in here if total + more <= work}
    return work in totals


def calendars() -> Iterator[tuple[list[int], int, int, int]]:
    """Five mornings, the work of a step, and how short and long its parts may be."""
    pick = random.Random(266)
    for _ in range(CALENDARS):
        smallest, longest = pick.choice([30, 45, 50]), pick.choice([60, 90, 120])
        gaps = [pick.randrange(30, OPEN + SLOT, SLOT) for _ in range(5)]
        yield gaps, pick.randrange(2 * smallest, 300, SLOT), smallest, longest


def rest(minutes: int) -> int:
    """15 minutes an hour, rounded up to 5, and never more than 30."""
    return min(30, -(-minutes // 20) * 5)


def tiring_day(gap: int, smallest: int, longest: int, energy: int) -> set[int]:
    """All amounts of draining work that fit in one gap, with the rest between the parts."""
    found, waiting = {(0, 0)}, [(0, 0)]  # (work so far, when the next part may start)
    while waiting:
        work, free = waiting.pop()
        for length in range(smallest, min(longest, energy - work, gap - free) + 1, SLOT):
            after = (work + length, free + length + rest(length))
            if after not in found:
                found.add(after)
                waiting.append(after)
    return {work for work, _ in found}


def tiring_calendars() -> Iterator[tuple[list[int], int, int, int, int]]:
    """The same for draining work, with the energy of a day, and only when the step fits in the first three evenings."""
    pick = random.Random(267)
    for _ in range(CALENDARS):
        smallest, longest = pick.choice([30, 45, 50, 60]), pick.choice([60, 90, 120])
        energy = pick.choice([90, 120, 180, 300])
        gaps = [pick.randrange(30, EVENING + SLOT, SLOT) for _ in range(5)]
        work = pick.randrange(2 * smallest, 500, SLOT)
        totals = {0}
        for gap in gaps[:3]:
            here = tiring_day(gap, smallest, longest, energy)
            totals = {total + more for total in totals for more in here if total + more <= work}
        if work in totals:
            yield gaps, work, smallest, longest, energy


def tiring_evenings(
    gaps: Sequence[int], work: int, smallest: int, longest: int, energy: int, due_after: int = 3
) -> Problem:
    """One draining step, due after some days, and from 18:00 to 22:00 only the first `gap` minutes are free."""
    dinners = [
        event(2 + n, at(12, 7, 18 + gap // 60, gap % 60) + timedelta(days=n), EVENING - gap)
        for n, gap in enumerate(gaps)
        if gap < EVENING
    ]
    return ask(
        chain(
            window_start=time(18), window_end=time(22), deadline=at(12, 7, 7) + timedelta(days=due_after), draining=True
        ),
        *dinners,
        steps=[StepSpec(10, 1, 1, duration_minutes=work, splittable=True, min_part_minutes=smallest)],
        limits=Limits(timedelta(minutes=longest), timedelta(minutes=energy), 15),
        horizon=timedelta(days=len(gaps)),
    )


def lengths(plan: Plan) -> list[int]:
    return [part.length // timedelta(minutes=1) for part in plan.placements[10].parts]


class SolverCutsTests(SimpleTestCase):
    def test_a_step_is_cut_to_meet_its_deadline(self) -> None:
        """An hour and then the long gap after the deadline is late; three times 50 minutes isn't."""
        plan = solve(mornings_of([60, 60, 60, 90], 150, 50, 120, due_after=3))
        self.assertEqual((plan.late, plan.unplaceable), ([], []))
        self.assertEqual(lengths(plan), [50, 50, 50])

    def test_two_parts_in_one_gap_leave_a_whole_part_for_the_next(self) -> None:
        """50 + 50 and 60. A whole hour first leaves 40 minutes of the first gap that no part can use."""
        plan = solve(mornings_of([100, 60], 160, 50, 60))
        self.assertEqual(plan.unplaceable, [])
        self.assertEqual(sum(lengths(plan)), 160)

    def test_what_can_be_placed_is(self) -> None:
        missed, possible = [], 0
        for gaps, work, smallest, longest in calendars():
            # (three mornings, or most steps fit easily)
            if can_be_cut(gaps[:3], work, smallest, longest):
                possible += 1
                if solve(mornings_of(gaps[:3], work, smallest, longest)).unplaceable:
                    missed.append((gaps[:3], work, smallest, longest))
        self.assertGreater(possible, 100)
        self.assertEqual(missed, [], f"{len(missed)} of {possible} steps fit, but have no place")

    def test_what_can_be_on_time_is(self) -> None:
        missed, possible = [], 0
        for gaps, work, smallest, longest in calendars():
            if can_be_cut(gaps[:3], work, smallest, longest):
                possible += 1
                plan = solve(mornings_of(gaps, work, smallest, longest, due_after=3))
                if plan.late or plan.unplaceable:
                    missed.append((gaps, work, smallest, longest))
        self.assertGreater(possible, 100)
        self.assertEqual(missed, [], f"{len(missed)} of {possible} steps could be on time, but aren't")

    def test_draining_work_that_can_be_on_time_is(self) -> None:
        """With its rest and the energy of each day, and without breaking another rule. On the first three days alone,
        what isn't on time has no place."""
        for days in (3, 5):
            missed, broken, possible = [], [], 0
            for gaps, *step in tiring_calendars():
                possible += 1
                work, smallest, longest, energy = step
                problem = tiring_evenings(gaps[:days], work, smallest, longest, energy)
                plan = solve(problem)
                if plan.late or plan.unplaceable:
                    missed.append((gaps[:days], step))
                if breaches := golden.check(problem, plan).breaches:
                    broken.append((gaps[:days], step, [str(breach) for breach in breaches]))
            with self.subTest(days=days):
                self.assertGreater(possible, 100)
                self.assertEqual(missed, [], f"{len(missed)} of {possible} steps could be on time, but aren't")
                self.assertEqual(broken[:3], [], f"{len(broken)} of {possible} plans break a rule")

    def test_a_day_that_is_too_full_already_is_left_out(self) -> None:
        """Other work can make a day heavier than what is asked of the others."""
        evening = {60: Cut(0, 60, 75, 1, Cut(0, 0, 0)), 0: Cut(0, 0, 0)}
        chosen = choose([evening, evening, evening], [60, -30, 60], 120)
        self.assertEqual([sum(length for _, length in cut.spots()) for cut in chosen], [60, 0, 60])

    def test_a_long_step_with_a_far_deadline_is_planned_quickly(self) -> None:
        """A hundred hours in sixty evenings don't fit: all ways to cut them are looked at, and none is found."""
        gaps = [30 + 35 * n % 100 for n in range(60)]
        problem = tiring_evenings(gaps, 6000, 50, 120, 180, due_after=60)
        with patch.object(Calendar, "fit", autospec=True, side_effect=Calendar.fit) as fit:
            self.assertEqual(solve(problem).unplaceable, [10])
        self.assertLess(fit.call_count, 100_000)


class RulesSeeCutsTests(SimpleTestCase):
    """The plans are written out here, so that these tests don't depend on what the solver does."""

    def written(self, problem: Problem, *parts: tuple[int, int], unplaceable: bool = False) -> Plan:
        """The step with parts of these (day of December, minutes), each at 07:00."""
        plan = plan_with(problem, {10: [at(12, day, 7) for day, _ in parts]})
        ends = {at(12, day, 7): at(12, day, 7) + timedelta(minutes=minutes) for day, minutes in parts}
        step = plan.placements[10]
        cut = tuple(replace(part, end=ends[part.start]) for part in step.parts)
        plan.placements[10] = replace(step, parts=cut, end=cut[-1].end, unplaceable=unplaceable)
        plan.events = [replace(e, end=ends[e.start]) if e.step_id == 10 else e for e in plan.events]
        plan.unplaceable = [10] if unplaceable else []
        return plan

    def test_a_late_step_that_could_be_cut_to_be_on_time(self) -> None:
        problem = mornings_of([60, 60, 60, 90], 150, 50, 120, due_after=3)
        late = self.written(problem, (7, 60), (10, 90))
        self.assertIn("deadlines_are_met", golden.check(problem, late).broken)

    def test_a_remainder_that_fits_when_a_gap_is_cut_in_two(self) -> None:
        problem = mornings_of([100, 60], 160, 50, 60)
        stranded = self.written(problem, (7, 60), (8, 50), unplaceable=True)
        self.assertIn("plans_all_it_can", golden.check(problem, stranded).broken)
