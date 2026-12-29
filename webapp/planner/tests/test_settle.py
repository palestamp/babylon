"""One change costs one plan: what a change shows afterwards comes from the plan it stored."""

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch

from django.test import TestCase

from planner import solver
from planner.models import Series, Skip, Step, StepPart
from planner.services import editing, scheduler
from planner.services.editing import PlannerError

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


@contextmanager
def counted_plans() -> Iterator[list[solver.Problem]]:
    """The problems solved inside the block that had chains in them: looking up an event alone is cheap."""
    solved: list[solver.Problem] = []
    real = solver.solve

    def solve(problem: solver.Problem) -> solver.Plan:
        if problem.steps:
            solved.append(problem)
        return real(problem)

    with patch("planner.solver.solve", solve):
        yield solved


class OnePlanTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.work = make_work()
        self.chain = make_chain(3)
        scheduler.replan(NOW)

    def part(self) -> StepPart:
        return StepPart.objects.get(step__series=self.chain, step__position=1)

    def rest(self) -> StepPart:
        return StepPart.objects.get(step__series=self.chain, step__position=1, done_at__isnull=True)

    def test_every_change_of_time_plans_once(self) -> None:
        changes = {
            "move an occurrence": lambda: editing.place_occurrence(self.work, at(12, 8, 9), at(12, 8, 10)),
            "resize an occurrence": lambda: editing.place_occurrence(self.work, at(12, 9, 9), minutes=480),
            "place an occurrence": lambda: editing.place_occurrence(self.work, at(12, 10, 9), at(12, 10, 10), 120),
            "retime the following": lambda: editing.place_occurrence(
                self.work, at(12, 14, 9), at(12, 14, 8), 480, "following"
            ),
            "move a part": lambda: editing.place_part(self.part(), at(12, 7, 18, 30)),
            "resize a part": lambda: editing.place_part(self.part(), minutes=45),
            "place a part": lambda: editing.place_part(self.part(), at(12, 7, 19), 30),
            "finish some of a part": lambda: editing.set_part_partly_done(self.part(), 10, "hour"),
            "finish some pages of a part": lambda: editing.set_part_amount_done(self.rest(), 20, "hour"),
        }
        Step.objects.filter(series=self.chain, position=1).update(amount=100, unit="pages")
        for name, change in changes.items():
            with self.subTest(name), counted_plans() as solved:
                change()
                self.assertEqual(len(solved), 1)

    def test_a_fresh_page_plans_once_and_a_stale_one_twice(self) -> None:
        with counted_plans() as solved:
            scheduler.current_synced(NOW)
        self.assertEqual(len(solved), 1)
        Step.objects.filter(series=self.chain).update(duration_minutes=30)
        with counted_plans() as solved:
            scheduler.current_synced(NOW)
        self.assertEqual(len(solved), 2)

    def test_the_settled_plan_is_the_one_a_page_reads_next(self) -> None:
        Step.objects.create(
            series=self.chain, position=4, title="Long", duration_minutes=400, splittable=True, min_part_minutes=60
        )
        Step.objects.filter(series=self.chain, position=2).update(duration_minutes=90)

        settled = scheduler.settle(NOW)
        snapshot, plan = scheduler.current(NOW)

        self.assertEqual(settled.plan, plan)  # with the rows of the parts it made
        self.assertCountEqual(settled.snapshot.parts, snapshot.parts)
        self.assertTrue(all(o.part_pk is not None for o in plan.occurrences if o.step is not None))

    def test_looking_up_an_event_finds_what_the_whole_plan_has(self) -> None:
        editing.place_occurrence(self.work, at(12, 8, 9), at(12, 8, 10))
        editing.place_occurrence(self.work, at(12, 14, 9), at(12, 14, 8), 480, "following")

        alone = [(o.key, o.start, o.end, o.moved_from) for o in scheduler.occurrences_of(self.work)]
        _, plan = scheduler.current(NOW)

        self.assertEqual(
            alone, [(o.key, o.start, o.end, o.moved_from) for o in plan.occurrences if o.series == self.work]
        )


class ChangedOccurrenceTests(FrozenClockMixin, TestCase):
    def test_going_back_to_its_own_time_and_length_forgets_the_change(self) -> None:
        work, key = make_work(), at(12, 8, 9)
        editing.place_occurrence(work, key, at(12, 8, 10), 120)
        self.assertEqual(Skip.objects.get().duration_minutes, 120)

        editing.place_occurrence(work, key, key)  # its own time, but still the length you gave it
        skip = Skip.objects.get()
        self.assertEqual((skip.moved_to, skip.duration_minutes), (key, 120))

        editing.place_occurrence(work, key, key, 540)
        self.assertFalse(Skip.objects.exists())

    def test_the_work_of_a_chain_is_not_an_occurrence(self) -> None:
        chain = make_chain(1)
        scheduler.replan(NOW)
        start = StepPart.objects.get().start

        with self.assertRaisesMessage(PlannerError, "No such occurrence"):
            editing.skip_occurrence(chain, start)
        self.assertFalse(Skip.objects.exists())
        self.assertEqual(Series.objects.get().kind, Series.Kind.CHAIN)
