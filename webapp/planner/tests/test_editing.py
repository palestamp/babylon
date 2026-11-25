from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase

from planner.forms import SeriesForm, StepForm
from planner.models import Series, Skip, Step
from planner.services import editing
from planner.services.editing import PlannerError
from planner.services.scheduler import replan

from .helpers import at, make_chain, make_work

NOW = at(12, 7, 7)


class FrozenClockMixin:
    """The services re-plan from the current time, so pin it to a known Monday morning."""

    def setUp(self) -> None:
        super().setUp()  # type: ignore[misc]  # cooperative mixin over TestCase
        patcher = patch("django.utils.timezone.now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)  # type: ignore[attr-defined]


class StepEditingTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(3)
        replan(NOW)
        self.first, self.second, self.third = Step.objects.filter(series=self.chain).order_by("position")

    def test_steps_are_finished_in_order(self) -> None:
        with self.assertRaisesMessage(PlannerError, "earlier steps"):
            editing.set_done(self.second, True, NOW)

        editing.set_done(self.first, True, at(12, 7, 18, 30))
        editing.set_done(self.second, True, at(12, 7, 19, 30))

        self.assertEqual(Step.objects.filter(done_at__isnull=False).count(), 2)
        with self.assertRaisesMessage(PlannerError, "earlier steps"):
            editing.set_done(self.first, True, NOW)  # already finished

    def test_finishing_early_pulls_the_tail_forward(self) -> None:
        before = Step.objects.get(pk=self.second.pk).start

        editing.set_done(self.first, True, at(12, 7, 8, 7))  # step 1 was planned for 18:00

        self.first.refresh_from_db()
        second = Step.objects.get(pk=self.second.pk)
        self.assertEqual(self.first.start, at(12, 7, 8, 7))
        self.assertEqual(self.first.end, at(12, 7, 9, 7))
        assert second.start is not None and before is not None
        self.assertLess(second.start, before)  # it follows the real finish, not the plan

    def test_finishing_late_keeps_the_time_it_had(self) -> None:
        planned = self.first.start

        editing.set_done(self.first, True, at(12, 8, 9))

        self.first.refresh_from_db()
        self.assertEqual(self.first.start, planned)

    def test_only_the_latest_finished_step_can_be_reopened(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 19))
        editing.set_done(self.second, True, at(12, 7, 20))

        with self.assertRaisesMessage(PlannerError, "latest finished"):
            editing.set_done(self.first, False)
        editing.set_done(self.second, False)

        self.second.refresh_from_db()
        self.assertIsNone(self.second.done_at)

    def test_moving_a_step_moves_its_tail_and_clearing_returns_it(self) -> None:
        original = [s.start for s in Step.objects.filter(series=self.chain).order_by("position")]

        editing.move_step(self.second, at(12, 10, 12))
        moved = [s.start for s in Step.objects.filter(series=self.chain).order_by("position")]
        editing.move_step(self.second, None)

        self.assertEqual(moved[0], original[0])
        self.assertEqual(moved[1:], [at(12, 10, 18), at(12, 10, 19)])
        self.assertEqual([s.start for s in Step.objects.filter(series=self.chain).order_by("position")], original)

    def test_a_finished_step_cannot_be_moved(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 19))

        with self.assertRaisesMessage(PlannerError, "can't be moved"):
            editing.move_step(self.first, at(12, 9, 18))

    def test_added_steps_go_to_the_end_and_are_placed(self) -> None:
        form = StepForm({"title": "Last", "description": "", "duration_minutes": "45"})
        self.assertTrue(form.is_valid())

        step = editing.add_step(self.chain, form)

        self.assertEqual(step.position, 4)
        self.assertIsNotNone(Step.objects.get(pk=step.pk).start)

    def test_only_chains_take_steps(self) -> None:
        form = StepForm({"title": "x", "duration_minutes": "5"})
        self.assertTrue(form.is_valid())

        with self.assertRaises(PlannerError):
            editing.add_step(make_work(), form)

    def test_deleting_a_step_closes_the_gap(self) -> None:
        editing.delete_step(self.first)

        starts = [s.start for s in Step.objects.filter(series=self.chain).order_by("position")]
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[0], self.first.start)  # the next step takes its place

    def test_editing_a_step_replans(self) -> None:
        form = StepForm({"title": "Longer", "description": "", "duration_minutes": "180"}, instance=self.first)
        self.assertTrue(form.is_valid())

        editing.save_step(form)

        edited = Step.objects.get(pk=self.first.pk)
        assert edited.start is not None and edited.end is not None
        self.assertEqual(edited.end - edited.start, timedelta(minutes=180))


class SeriesEditingTests(FrozenClockMixin, TestCase):
    def test_skipping_and_restoring_an_occurrence(self) -> None:
        work = make_work(until=at(12, 9, 9))

        editing.skip_occurrence(work, at(12, 8, 9))
        self.assertTrue(Skip.objects.filter(series=work).exists())
        editing.restore_occurrence(Skip.objects.get(series=work))

        self.assertFalse(Skip.objects.exists())

    def test_skipping_something_that_is_not_an_occurrence_is_refused(self) -> None:
        work = make_work()

        with self.assertRaisesMessage(PlannerError, "No such occurrence"):
            editing.skip_occurrence(work, at(12, 8, 10))  # work starts at 09:00

    def test_the_form_clears_what_the_kind_does_not_use(self) -> None:
        form = SeriesForm(
            {
                "title": "Dentist",
                "kind": "single",
                "priority": "5",
                "color": "#336699",
                "start": "2026-12-08T10:00",
                "duration_minutes": "30",
                "rrule": "FREQ=DAILY",
                "min_gap_minutes": "90",
                "weekdays": ["0"],
            }
        )
        self.assertTrue(form.is_valid(), form.errors)

        series = editing.save_series(form)

        self.assertEqual((series.rrule, series.min_gap_minutes, series.until), ("", 0, None))

    def test_a_chain_needs_a_day(self) -> None:
        form = SeriesForm({"title": "x", "kind": "chain", "priority": "1", "color": "#336699", "min_gap_minutes": "0"})

        self.assertFalse(form.is_valid())
        self.assertIn("weekdays", form.errors)

    def test_an_existing_series_keeps_its_kind(self) -> None:
        chain = make_chain(1)
        form = SeriesForm(
            {
                "title": "Renamed",
                "kind": "single",
                "priority": "1",
                "color": "#336699",
                "min_gap_minutes": "0",
                "weekdays": ["0"],
            },
            instance=chain,
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(editing.save_series(form).kind, Series.Kind.CHAIN)
