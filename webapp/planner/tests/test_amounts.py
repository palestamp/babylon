"""Steps counted in a unit of their own, like pages."""

from datetime import time, timedelta

from django.test import TestCase

from planner.forms import StepForm
from planner.models import Step, StepPart
from planner.services import editing, history
from planner.services.amounts import Left, work_left
from planner.services.editing import PlannerError
from planner.services.scheduler import replan
from planner.solver import in_minutes

from .helpers import NOW, FrozenClockMixin, at, fresh, make_chain


class AmountTests(FrozenClockMixin, TestCase):
    """An hour for 100 pages, from Monday 07:00."""

    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(1, opens=time(7))
        self.step = self.chain.steps.get()
        self.change(amount=100, unit="pages")

    def change(self, **fields: object) -> None:
        Step.objects.filter(pk=self.step.pk).update(**fields)
        self.step.refresh_from_db()
        replan(NOW)

    def next(self) -> StepPart:
        part = self.step.parts.filter(done_at__isnull=True).order_by("index").first()
        assert part is not None
        return part

    def left(self) -> Left:
        self.step.refresh_from_db()
        left = work_left(self.step, self.step.parts.all())
        assert left is not None
        return left

    def split(self) -> None:
        """Two parts of 30 minutes, the second one in the evening."""
        self.change(splittable=True)
        part = self.next()
        part.end = part.start + timedelta(minutes=30)
        part.save()
        StepPart.objects.create(step=self.step, index=1, start=at(12, 7, 18), end=at(12, 7, 18, 30))

    def test_half_of_the_pages_are_half_of_the_time(self) -> None:
        done = editing.set_part_amount_done(self.next(), 50, "hour", at(12, 7, 7, 40))

        self.assertEqual((done.minutes, done.finished, done.start), (30, False, at(12, 7, 8, 40)))
        first = self.step.parts.get(done_at__isnull=False)
        self.assertEqual((first.start, first.end, first.amount), (at(12, 7, 7, 10), at(12, 7, 7, 40), 50))
        self.assertEqual(in_minutes(self.next().length), 30)
        self.assertEqual(self.left(), Left(50, 30, "pages"))

    def test_pages_are_never_lost_to_rounding(self) -> None:
        for pages in (33, 1, 32):  # one page counts for the shortest time there is
            editing.set_part_amount_done(self.next(), pages, "now", at(12, 7, 8))

        self.assertEqual(self.left().amount, 34)

    def test_all_that_is_left_finishes_the_step(self) -> None:
        editing.set_part_amount_done(self.next(), 50, "now", at(12, 7, 7, 30))
        done = editing.set_part_amount_done(self.next(), 50, "now", at(12, 7, 8))

        self.assertTrue(done.finished)
        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

    def test_more_than_the_part_was_planned_for(self) -> None:
        for name, now in [("under way", at(12, 7, 7, 20)), ("just over", at(12, 7, 7, 35))]:
            with fresh(self, name):
                self.split()

                done = editing.set_part_amount_done(self.next(), 70, "now", now)

                self.assertEqual(done.minutes, 42)
                first = self.step.parts.get(done_at__isnull=False)
                self.assertEqual((first.start, first.end), (now - timedelta(minutes=42), now))  # not in the future
                self.assertEqual(self.left(), Left(30, 18, "pages"))
                unfinished = self.step.parts.filter(done_at__isnull=True)
                self.assertEqual(sum(in_minutes(part.length) for part in unfinished), 18)

    def test_a_part_ticked_off_counts_for_its_share(self) -> None:
        self.split()

        editing.set_part_done(self.next(), True, at(12, 7, 7, 30))

        self.assertEqual(self.left(), Left(50, 30, "pages"))

    def test_another_length_leaves_the_pages_alone(self) -> None:
        editing.set_part_amount_done(self.next(), 50, "now", at(12, 7, 7, 30))
        self.change(duration_minutes=90)  # it goes slower than you thought

        self.assertEqual(self.left(), Left(50, 60, "pages"))
        self.assertEqual(editing.set_part_amount_done(self.next(), 10, "now", at(12, 7, 8)).minutes, 12)

    def test_reopening_and_undo(self) -> None:
        before = history.capture()
        editing.set_part_amount_done(self.next(), 50, "now", at(12, 7, 7, 30))
        revision = history.record_if_changed("finished some of a part", before)
        assert revision is not None

        with fresh(self, "reopened"):
            editing.set_part_done(self.step.parts.get(done_at__isnull=False), False, at(12, 7, 7, 30))
            self.assertEqual(self.left().amount, 100)
        with fresh(self, "undone"):
            history.undo(revision.pk)
            self.assertEqual(self.left().amount, 100)

    def test_saying_where_you_are_counts_from_the_last_time(self) -> None:
        editing.set_part_amount_done(self.next(), 50, "now", at(12, 7, 7, 30), reached=True)
        done = editing.set_part_amount_done(self.next(), 60, "now", at(12, 7, 8), reached=True)

        self.assertEqual((done.amount, self.left().amount), (10, 40))
        for reached in (0, 60, 101):
            with self.subTest(reached), self.assertRaisesMessage(PlannerError, "Enter a total from 61 to 100."):
                editing.set_part_amount_done(self.next(), reached, "now", at(12, 7, 8, 30), reached=True)

    def test_what_is_refused(self) -> None:
        for amount in (0, -5, 101):
            with self.subTest(amount), self.assertRaisesMessage(PlannerError, "from 1 to 100"):
                editing.set_part_amount_done(self.next(), amount, "hour", NOW)
        self.change(duration_minutes=8)
        with self.assertRaisesMessage(PlannerError, "Too little time"):
            editing.set_part_amount_done(self.next(), 50, "hour", NOW)
        self.change(amount=None, unit="")
        with self.assertRaisesMessage(PlannerError, "in minutes only"):
            editing.set_part_amount_done(self.next(), 50, "hour", NOW)

    def form(self, **changes: object) -> StepForm:
        self.step.refresh_from_db()
        data = {"title": "Kant", "duration_minutes": 60, "amount": 100, "unit": "pages"}
        return StepForm({**data, **changes}, instance=self.step)

    def test_the_form_wants_both_or_neither(self) -> None:
        self.assertTrue(self.form().is_valid())
        self.assertTrue(self.form(amount="", unit="").is_valid())
        self.assertIn("amount", self.form(amount="").errors)
        self.assertIn("unit", self.form(unit="").errors)
        self.assertIn("amount", self.form(amount=0).errors)

    def test_changing_what_a_step_under_way_is_counted_in(self) -> None:
        editing.set_part_amount_done(self.next(), 50, "now", at(12, 7, 7, 30))

        self.assertIn("already completed 50 pages. Enter a total greater than 50.", str(self.form(amount=50).errors))
        form = self.form(amount=10, unit="chapters")
        self.assertTrue(form.is_valid(), form.errors)
        editing.save_step(form)

        self.assertEqual(self.left(), Left(5, 30, "chapters"))  # by the time it took
