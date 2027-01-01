"""One change costs one plan: what a change shows afterwards comes from the plan it stored."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from planner import solver
from planner.models import DayBudget, GoogleSync, Series, Skip, Step, StepPart
from planner.services import config, editing, scheduler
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
        scheduler.forget_plan()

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
            scheduler.forget_plan()
            with self.subTest(name), counted_plans() as solved:
                change()
                self.assertEqual(len(solved), 1)

    def test_a_fresh_page_and_a_stale_one_plan_once(self) -> None:
        with counted_plans() as solved:
            scheduler.current_synced(NOW)
        self.assertEqual(len(solved), 1)
        Step.objects.filter(series=self.chain).update(duration_minutes=30)
        with counted_plans() as solved:
            scheduler.current_synced(NOW)
        self.assertEqual(len(solved), 1)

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


class ReuseTests(FrozenClockMixin, TestCase):
    """A page read reuses the last plan while nothing it was made from differs."""

    def setUp(self) -> None:
        super().setUp()
        self.work = make_work()
        self.chain = make_chain(3)
        scheduler.replan(NOW)
        scheduler.forget_plan()
        scheduler.current_synced(NOW)

    def reads(self, now: datetime = NOW) -> int:
        """How often reading the planner at `now` solves."""
        with counted_plans() as solved:
            scheduler.current_synced(now)
        return len(solved)

    def test_reading_again_solves_and_writes_nothing(self) -> None:
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.reads(), 0)
        self.assertFalse([q for q in queries if q["sql"].startswith(("INSERT", "UPDATE", "DELETE"))])

    def test_time_passing_the_minute_solves_again(self) -> None:
        self.assertEqual(self.reads(NOW + timedelta(seconds=1)), 1)
        self.assertEqual(self.reads(NOW + timedelta(seconds=59)), 0)
        self.assertEqual(self.reads(NOW + timedelta(seconds=61)), 1)

    def test_a_frozen_part_is_judged_at_the_time_of_the_read(self) -> None:
        config.save({"freeze_hours": 24})
        scheduler.current_synced(NOW)
        part = StepPart.objects.get(step__position=1)
        later = part.start + timedelta(minutes=1)  # it has begun

        kept = scheduler.current(later)[1]
        scheduler.forget_plan()

        self.assertEqual(kept, scheduler.current(later)[1])

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_WORK_CALENDAR_ID="me@example.com")
    def test_a_work_calendar_going_stale_is_noticed(self) -> None:
        GoogleSync.objects.create(busy=True, calendar_id="me@example.com", synced_at=NOW - timedelta(minutes=59))
        scheduler.current_synced(NOW)
        self.assertEqual(scheduler.current(NOW)[1].warning, "")

        with counted_plans() as solved:
            stale = scheduler.current(NOW + timedelta(minutes=2))[1]

        self.assertEqual(len(solved), 1)
        self.assertNotEqual(stale.warning, "")
        self.assertTrue(any(o.series.kind == Series.Kind.BUSY for o in stale.occurrences))  # assumed busy

    def test_every_kind_of_change_solves_again(self) -> None:
        # rows written directly, as another process would: nothing tells this one about them
        key = at(12, 8, 9)
        changes: dict[str, Callable[[], object]] = {
            "a series": lambda: Series.objects.filter(pk=self.work.pk).update(duration_minutes=480),
            "a step": lambda: Step.objects.filter(series=self.chain, position=2).update(duration_minutes=30),
            "a part": lambda: StepPart.objects.filter(step__position=1).update(pinned=True),
            "an occurrence": lambda: Skip.objects.create(series=self.work, original_start=key),
            "a setting": lambda: config.save({"max_block_minutes": 30}),
            "a day's budget": lambda: DayBudget.objects.create(date=key.date(), minutes=0),
            "a dependency": lambda: self.chain.depends_on.add(make_chain(1, title="Before")),
        }
        for name, change in changes.items():
            with self.subTest(name):
                change()
                self.assertEqual(self.reads(), 1)

    def test_a_reused_plan_is_what_solving_afresh_gives(self) -> None:
        with counted_plans() as solved:
            reused = scheduler.current(NOW)[1]
            scheduler.forget_plan()
            fresh_plan = scheduler.current(NOW)[1]
        self.assertEqual(len(solved), 1)
        self.assertEqual(reused, fresh_plan)

    def test_asking_about_other_calendars_keeps_the_stored_one(self) -> None:
        scheduler.occurrences_of(self.work)
        scheduler.plan_for(scheduler.load(), NOW + timedelta(days=1), scheduler.stored_limits())
        self.assertEqual(self.reads(), 0)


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

        with self.assertRaisesMessage(PlannerError, "This event is no longer scheduled at that time."):
            editing.skip_occurrence(chain, start)
        self.assertFalse(Skip.objects.exists())
        self.assertEqual(Series.objects.get().kind, Series.Kind.CHAIN)
