from datetime import timedelta

from django.test import TestCase

from planner.forms import SeriesForm, StepForm
from planner.models import Series, Skip, Step, StepPart
from planner.services import editing
from planner.services.editing import PlannerError
from planner.services.scheduler import replan

from .helpers import NOW, PRESET, FrozenClockMixin, at, make_chain, make_plan, make_work


class StepEditingTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(3)
        replan(NOW)
        self.first, self.second, self.third = Step.objects.filter(series=self.chain).order_by("position")

    def test_steps_are_finished_in_order(self) -> None:
        with self.assertRaisesMessage(PlannerError, "Complete “Step 1” first."):
            editing.set_done(self.second, True, NOW)

        editing.set_done(self.first, True, at(12, 7, 18, 30))
        editing.set_done(self.second, True, at(12, 7, 19, 30))

        self.assertEqual(Step.objects.filter(done_at__isnull=False).count(), 2)
        with self.assertRaisesMessage(PlannerError, "Complete “Step 3” first."):
            editing.set_done(self.first, True, NOW)  # already finished

    def test_finishing_early_pulls_the_tail_forward(self) -> None:
        before = Step.objects.get(pk=self.second.pk).start

        editing.set_done(self.first, True, at(12, 7, 8, 7))  # step 1 was planned for 18:00

        self.first.refresh_from_db()
        second = Step.objects.get(pk=self.second.pk)
        self.assertEqual(self.first.start, at(12, 7, 7, 7))  # it took an hour and ended when you ticked it
        self.assertEqual(self.first.end, at(12, 7, 8, 7))
        assert second.start is not None and before is not None
        self.assertLess(second.start, before)  # it follows the real finish, not the plan

    def test_finishing_late_keeps_the_time_it_had(self) -> None:
        planned = self.first.start

        editing.set_done(self.first, True, at(12, 8, 9))

        self.first.refresh_from_db()
        self.assertEqual(self.first.start, planned)

    def test_a_step_finished_ahead_of_plan_ends_when_ticked_not_an_hour_later(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 8, 7))

        result = make_plan(at(12, 7, 8, 7))

        self.assertFalse(any(o.end > at(12, 7, 8, 7) for o in result.occurrences if o.done))
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 18))  # nothing holds the next one back

    def test_a_step_with_a_part_under_way_and_one_ahead_ends_when_ticked(self) -> None:
        step = make_chain(0, title="Split", opens=None, closes=None)
        long = Step.objects.create(series=step, position=1, title="Long", duration_minutes=300, splittable=True)
        for index, (begin, end) in enumerate(((7, 8), (9, 10), (14, 17))):
            StepPart.objects.create(step=long, index=index, start=at(12, 7, begin), end=at(12, 7, end))

        editing.set_done(long, True, at(12, 7, 9, 20))

        parts = list(long.parts.order_by("index"))
        self.assertEqual([(p.start, p.end) for p in parts][0], (at(12, 7, 7), at(12, 7, 8)))  # already over: kept
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[1].end, at(12, 7, 9, 20))  # the rest ended when you ticked it
        self.assertEqual(sum((p.length for p in parts), timedelta()), timedelta(minutes=300))
        self.assertTrue(all(p.done_at is not None for p in parts))

    def test_moving_a_part_pins_it_and_finishing_or_moving_the_step_unpins_it(self) -> None:
        first = self.first.parts.get()
        second = self.second.parts.get()
        editing.place_part(second, second.start)  # any unfinished part can be pinned, not only the next one
        self.assertTrue(StepPart.objects.get(pk=second.pk).pinned)
        editing.unpin_part(second)
        self.assertFalse(StepPart.objects.get(pk=second.pk).pinned)

        editing.place_part(first, first.start)
        self.assertTrue(StepPart.objects.get(pk=first.pk).pinned)
        editing.move_step(self.first, at(12, 8, 18))
        self.assertFalse(StepPart.objects.get(pk=first.pk).pinned)

        part = self.first.parts.get()
        editing.place_part(part, part.start)
        editing.set_done(self.first, True, at(12, 8, 19))
        self.assertFalse(self.first.parts.get().pinned)

    def test_pinning_one_part_of_a_split_step_leaves_the_others_free(self) -> None:
        series = make_chain(0, title="Split", opens=None, closes=None)
        step = Step.objects.create(series=series, position=1, title="Long", duration_minutes=120, splittable=True)
        one = StepPart.objects.create(step=step, index=0, start=at(12, 7, 9), end=at(12, 7, 10))
        two = StepPart.objects.create(step=step, index=1, start=at(12, 7, 14), end=at(12, 7, 15))

        editing.place_part(one, one.start)

        self.assertEqual(list(StepPart.objects.filter(pinned=True)), [one])
        two.refresh_from_db()
        editing.place_part(two, two.start)
        self.assertEqual(set(StepPart.objects.filter(pinned=True)), {one, two})

    def test_setting_the_time_of_a_part_places_and_pins_it(self) -> None:
        part = self.first.parts.get()

        overlaps = editing.place_part(part, at(12, 7, 17, 30))

        part.refresh_from_db()
        self.assertEqual((part.start, part.end), (at(12, 7, 17, 30), at(12, 7, 18, 30)))
        self.assertTrue(part.pinned)
        self.assertEqual(overlaps, [])
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 18, 30))  # the rest follows it

    def test_setting_a_time_reports_what_it_overlaps(self) -> None:
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 18), duration_minutes=60
        )

        overlaps = editing.place_part(self.first.parts.get(), at(12, 7, 18, 30))

        self.assertEqual(overlaps, ["Gym"])
        self.assertTrue(self.first.parts.get().pinned)

    def test_a_time_keeps_the_chain_in_order_and_follows_finished_work(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 8))
        with self.assertRaisesMessage(PlannerError, "“Step 1” has recorded work until"):
            editing.place_part(self.second.parts.get(), at(12, 7, 7, 30))

        series = make_chain(0, title="Split", opens=None, closes=None)
        step = Step.objects.create(series=series, position=1, title="Long", duration_minutes=120, splittable=True)
        StepPart.objects.create(step=step, index=0, start=at(12, 7, 9), end=at(12, 7, 10), done_at=at(12, 7, 10))
        two = StepPart.objects.create(step=step, index=1, start=at(12, 7, 14), end=at(12, 7, 15))
        with self.assertRaisesMessage(PlannerError, "Block 1 of this step has recorded work until"):
            editing.place_part(two, at(12, 7, 9, 30))

    def test_a_step_that_was_never_placed_ends_when_ticked(self) -> None:
        series = make_chain(0, title="Fresh", opens=None, closes=None)
        step = Step.objects.create(series=series, position=1, title="New", duration_minutes=45)

        editing.set_done(step, True, at(12, 7, 8, 30))

        part = step.parts.get()
        self.assertEqual((part.start, part.end), (at(12, 7, 7, 45), at(12, 7, 8, 30)))

    def test_a_part_finished_ahead_of_plan_ends_when_ticked(self) -> None:
        series = make_chain(0, title="Split", opens=None, closes=None)
        step = Step.objects.create(series=series, position=1, title="Long", duration_minutes=120, splittable=True)
        part = StepPart.objects.create(step=step, index=0, start=at(12, 7, 14), end=at(12, 7, 16))

        editing.set_part_done(part, True, at(12, 7, 9, 30))

        part.refresh_from_db()
        self.assertEqual((part.start, part.end), (at(12, 7, 7, 30), at(12, 7, 9, 30)))

    def test_a_part_that_is_already_over_keeps_its_time(self) -> None:
        series = make_chain(0, title="Split", opens=None, closes=None)
        step = Step.objects.create(series=series, position=1, title="Long", duration_minutes=120, splittable=True)
        part = StepPart.objects.create(step=step, index=0, start=at(12, 7, 8), end=at(12, 7, 9))

        editing.set_part_done(part, True, at(12, 7, 11))

        part.refresh_from_db()
        self.assertEqual((part.start, part.end), (at(12, 7, 8), at(12, 7, 9)))
        self.assertEqual(part.done_at, at(12, 7, 11))

    def test_a_step_cannot_be_reopened_while_a_later_one_has_a_finished_part(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 18, 30))
        editing.set_done(self.second, True, at(12, 7, 19, 30))
        StepPart.objects.filter(step=self.third).update(done_at=at(12, 7, 21))  # the third was started

        with self.assertRaisesMessage(PlannerError, "Only the most recently completed step can be reopened."):
            editing.set_done(self.second, False)

    def test_only_the_latest_finished_step_can_be_reopened(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 19))
        editing.set_done(self.second, True, at(12, 7, 20))

        with self.assertRaisesMessage(PlannerError, "Only the most recently completed step can be reopened."):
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

        with self.assertRaisesMessage(PlannerError, "The dates of a completed step can't be changed."):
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
        form = StepForm({"title": "Longer", "description": "", "duration_minutes": "120"}, instance=self.first)
        self.assertTrue(form.is_valid())

        editing.save_step(form)

        edited = Step.objects.get(pk=self.first.pk)
        assert edited.start is not None and edited.end is not None
        self.assertEqual(edited.end - edited.start, timedelta(minutes=120))


class SeriesEditingTests(FrozenClockMixin, TestCase):
    def test_moving_one_occurrence_and_moving_it_again_or_back(self) -> None:
        therapy = Series.objects.create(
            title="Therapy",
            kind=Series.Kind.RECURRING,
            priority=20,
            start=at(12, 8, 17),
            duration_minutes=50,
            rrule="FREQ=WEEKLY;BYDAY=TU",
        )

        overlaps = editing.place_occurrence(therapy, at(12, 8, 17), at(12, 11, 11))
        editing.place_occurrence(therapy, at(12, 8, 17), at(12, 11, 12))  # the original key still identifies it

        change = Skip.objects.get()
        self.assertEqual((overlaps, change.moved_to), ([], at(12, 11, 12)))
        editing.restore_occurrence(change)
        self.assertFalse(Skip.objects.exists())
        with self.assertRaisesMessage(PlannerError, "This event is no longer scheduled at that time."):
            editing.place_occurrence(therapy, at(12, 9, 17), at(12, 11, 11))
        with self.assertRaisesMessage(PlannerError, "Nothing changed"):
            editing.place_occurrence(therapy, at(12, 8, 17), at(12, 8, 17))

    def test_a_moved_occurrence_reports_what_it_overlaps_and_can_still_be_skipped(self) -> None:
        therapy = Series.objects.create(
            title="Therapy",
            kind=Series.Kind.RECURRING,
            priority=20,
            start=at(12, 8, 17),
            duration_minutes=50,
            rrule="FREQ=WEEKLY;BYDAY=TU",
        )
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=90, start=at(12, 11, 11), duration_minutes=60
        )

        self.assertEqual(editing.place_occurrence(therapy, at(12, 8, 17), at(12, 11, 11, 30)), ["Gym"])
        editing.skip_occurrence(therapy, at(12, 8, 17))

        self.assertIsNone(Skip.objects.get().moved_to)  # now cancelled instead

    def test_skipping_and_restoring_an_occurrence(self) -> None:
        work = make_work(until=at(12, 9, 9))

        editing.skip_occurrence(work, at(12, 8, 9))
        self.assertTrue(Skip.objects.filter(series=work).exists())
        editing.restore_occurrence(Skip.objects.get(series=work))

        self.assertFalse(Skip.objects.exists())

    def test_skipping_something_that_is_not_an_occurrence_is_refused(self) -> None:
        work = make_work()

        with self.assertRaisesMessage(PlannerError, "This event is no longer scheduled at that time."):
            editing.skip_occurrence(work, at(12, 8, 10))  # work starts at 09:00

    def test_the_form_clears_what_the_kind_does_not_use(self) -> None:
        form = SeriesForm(
            {
                "title": "Dentist",
                "kind": "single",
                "priority": "5",
                "color": PRESET,
                "start_0": "2026-12-08",
                "start_1": "10:00",
                "duration_minutes": "30",
                "rrule": "FREQ=DAILY",
                "weekdays": ["0"],
            }
        )
        self.assertTrue(form.is_valid(), form.errors)

        series = editing.save_series(form)

        self.assertEqual((series.rrule, series.until), ("", None))

    def test_a_chain_needs_a_day(self) -> None:
        form = SeriesForm({"title": "x", "kind": "chain", "priority": "1", "color": PRESET})

        self.assertFalse(form.is_valid())
        self.assertIn("weekdays", form.errors)

    def test_an_existing_series_keeps_its_kind(self) -> None:
        chain = make_chain(1)
        form = SeriesForm(
            {
                "title": "Renamed",
                "kind": "single",
                "priority": "1",
                "color": PRESET,
                "weekdays": ["0"],
            },
            instance=chain,
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(editing.save_series(form).kind, Series.Kind.CHAIN)
