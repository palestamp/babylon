from datetime import time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.models import Series, Skip, Step, StepPart
from planner.services import editing
from planner.services.editing import PlannerError
from planner.services.scheduler import replan

from .dialogs import dialogs, step_panels, week_steps
from .helpers import NOW, FrozenClockMixin, at, make_chain, make_plan, make_work


class ManualPartTests(FrozenClockMixin, TestCase):
    """What you place by hand is pinned: it stays, whatever its step or priority, until you unpin it."""

    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(3)
        replan(NOW)
        self.first, self.second, self.third = Step.objects.filter(series=self.chain).order_by("position")

    def test_a_part_of_a_later_step_can_be_placed_and_it_stays(self) -> None:
        editing.place_part(self.third.parts.get(), at(12, 9, 19))

        replan(NOW)

        part = self.third.parts.get()
        self.assertEqual((part.start, part.pinned), (at(12, 9, 19), True))
        self.assertEqual(Step.objects.get(pk=self.first.pk).start, at(12, 7, 18))  # the others plan before it
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 19))

    def test_pins_of_a_chain_stay_in_order(self) -> None:
        editing.place_part(self.second.parts.get(), at(12, 8, 19))

        with self.assertRaisesMessage(PlannerError, "“Step 2” is fixed until Tuesday at 20:00."):
            editing.place_part(self.third.parts.get(), at(12, 8, 19, 30))
        with self.assertRaisesMessage(PlannerError, "“Step 2” comes later and is fixed on Tuesday at 19:00."):
            editing.place_part(self.first.parts.get(), at(12, 8, 18, 30))

    def test_unpinning_gives_it_back_to_the_planner(self) -> None:
        editing.place_part(self.third.parts.get(), at(12, 9, 19))

        editing.unpin_part(self.third.parts.get())

        self.assertEqual(self.third.parts.get().start, at(12, 7, 20))
        self.assertFalse(self.third.parts.get().pinned)

    def test_a_part_you_pinned_overlaps_an_event_of_higher_priority(self) -> None:
        make_work(priority=90)  # Work on Tuesday 8 December, 09:00-18:00
        overlaps = editing.place_part(self.first.parts.get(), at(12, 8, 10))

        plan = make_plan(NOW)

        self.assertEqual(overlaps, ["Work"])
        work = next(o for o in plan.occurrences if o.start == at(12, 8, 9) and o.series.title == "Work")
        self.assertEqual(work.end, at(12, 8, 18))  # events never give way to what you pinned: both stay
        mine = next(o for o in plan.occurrences if o.step == self.first)
        self.assertTrue(mine.pinned)
        self.assertEqual(mine.start, at(12, 8, 10))

    def test_moving_and_resizing_a_later_part_keeps_the_length_you_chose(self) -> None:
        series = make_chain(0, title="Split", opens=time(9), closes=time(22))
        step = Step.objects.create(series=series, position=1, title="Long", duration_minutes=240, splittable=True)
        StepPart.objects.create(step=step, index=0, start=at(12, 7, 9), end=at(12, 7, 11))
        two = StepPart.objects.create(step=step, index=1, start=at(12, 7, 12), end=at(12, 7, 14))

        editing.place_part(two, at(12, 8, 14), 90)

        two.refresh_from_db()
        step.refresh_from_db()
        self.assertEqual((two.start, two.end, two.pinned), (at(12, 8, 14), at(12, 8, 15, 30), True))
        self.assertEqual(step.duration_minutes, 210)

    def test_finished_work_cannot_be_moved_into_the_future(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 18, 30))

        with self.assertRaisesMessage(PlannerError, "in the future"):
            editing.place_part(self.first.parts.get(), at(12, 9, 19))

    def test_the_deadline_search_keeps_it(self) -> None:
        editing.place_part(self.second.parts.get(), at(12, 9, 19))
        Series.objects.filter(pk=self.chain.pk).update(deadline=at(12, 20))

        replan(NOW)

        self.assertEqual(StepPart.objects.get(step=self.second).start, at(12, 9, 19))

    def test_a_step_made_longer_has_no_room_before_a_later_pin(self) -> None:
        editing.place_part(self.second.parts.get(), at(12, 7, 19, 30))
        Step.objects.filter(pk=self.first.pk).update(duration_minutes=240)

        replan(NOW)

        self.assertEqual(self.second.parts.get().start, at(12, 7, 19, 30))  # the pin stays
        first = Step.objects.get(pk=self.first.pk)
        self.assertEqual((first.start, first.late, first.unplaceable), (None, True, False))


class ManualOccurrenceTests(FrozenClockMixin, TestCase):
    def test_a_single_event_can_be_moved_and_unmarked(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 10), duration_minutes=60
        )

        editing.place_occurrence(dentist, at(12, 9, 10), at(12, 10, 15))

        moved = next(o for o in make_plan(NOW).occurrences if o.series == dentist)
        self.assertEqual((moved.start, moved.pinned), (at(12, 10, 15), True))
        editing.restore_occurrence(Skip.objects.get())
        self.assertEqual(next(o for o in make_plan(NOW).occurrences if o.series == dentist).start, at(12, 9, 10))

    def test_editing_the_start_of_a_single_event_clears_an_old_move(self) -> None:
        from planner.forms import SeriesForm

        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 10), duration_minutes=60
        )
        editing.place_occurrence(dentist, at(12, 9, 10), at(12, 10, 15))
        base = SeriesForm(instance=dentist)
        data = {name: base[name].value() for name in base.fields if name != "start"}
        form = SeriesForm({**data, "start_0": "2026-12-11", "start_1": "08:00"}, instance=dentist)
        self.assertTrue(form.is_valid(), form.errors)

        editing.save_series(form)

        self.assertFalse(Skip.objects.exists())

    def test_a_moved_occurrence_overlaps_a_higher_priority_event(self) -> None:
        make_work(priority=10)
        trip = Series.objects.create(
            title="Trip", kind=Series.Kind.SINGLE, priority=90, start=at(12, 10, 10), duration_minutes=120
        )

        editing.place_occurrence(make_work(title="Gym", priority=1, duration_minutes=60), at(12, 7, 9), at(12, 10, 10))

        plan = make_plan(NOW)
        self.assertEqual(next(o for o in plan.occurrences if o.series == trip).start, at(12, 10, 10))
        gym = next(o for o in plan.occurrences if o.series.title == "Gym" and o.start == at(12, 10, 10))
        self.assertTrue(gym.pinned)

    def test_chains_are_not_moved_as_occurrences(self) -> None:
        chain = make_chain(1)

        with self.assertRaisesMessage(PlannerError, "Blocks of a step are moved individually."):
            editing.place_occurrence(chain, at(12, 7, 18), at(12, 8, 18))


class ManualPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_week_blocks_you_can_move_are_draggable_and_pinned_ones_are_marked(self) -> None:
        chain = make_chain(2, opens=None, closes=None)
        replan(NOW)
        first = chain.steps.order_by("position").first()
        assert first is not None
        editing.place_part(first.parts.get(), at(12, 9, 19))

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertEqual(page.count("data-move="), 2)  # both parts: they are later than NOW
        self.assertIn("week-event pinned", page)
        self.assertEqual(page.count('class="week-mark"'), 1)  # only the block you placed by hand
        self.assertEqual([step["planned"]["label"] for step in week_steps(page)].count("Fixed time"), 1)

    def test_the_week_can_be_swapped_in_place(self) -> None:
        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertIn('id="week-body"', page)
        self.assertIn('id="messages"', page)

    def test_finished_blocks_can_be_dragged_to_when_they_happened(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        editing.set_done(chain.steps.get(), True, at(12, 7, 18, 30))

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertIn("data-move=", page)

    def test_every_part_of_the_series_page_opens_in_its_week(self) -> None:
        chain = make_chain(3)
        replan(NOW)

        page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        for part in StepPart.objects.filter(step__series=chain):
            day = timezone.localdate(part.start).isoformat()
            links = [shown["week"] for step in step_panels(page.content.decode()) for shown in step["upcoming"]]
            self.assertEqual(links.count(f"{reverse('planner:week')}?start={day}#part-{part.pk}"), 1)
            self.assertContains(self.client.get(reverse("planner:week"), {"start": day}), f'data-part="{part.pk}"')

    def test_a_refused_move_is_explained(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        StepPart.objects.filter(step__series=chain, step__position=1).update(pinned=True)
        second = chain.steps.order_by("position").last()
        assert second is not None

        response = self.client.post(
            reverse("planner:place"),
            {"kind": "part", "id": second.parts.get().pk, "when_0": "2026-12-07", "when_1": "17:00"},
            follow=True,
        )

        self.assertContains(response, "“Step 1” is fixed until Monday at")
        self.assertEqual(second.parts.get().start, at(12, 7, 19))


class ResizeTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_resizing_one_occurrence_leaves_the_rest_of_the_series(self) -> None:
        work = make_work()  # Mon-Fri 09:00-18:00

        editing.place_occurrence(work, at(12, 8, 9), minutes=120)

        lengths = {
            o.start.day: o.minutes
            for o in make_plan(NOW).occurrences
            if o.series == work and o.start.month == 12 and o.start.day < 11
        }
        self.assertEqual(lengths[8], 120)
        self.assertEqual({lengths[7], lengths[9]}, {540})
        resized = next(o for o in make_plan(NOW).occurrences if o.series == work and o.start.day == 8)
        self.assertFalse(resized.pinned)  # only a start you chose counts as placed by hand
        self.assertEqual(resized.start, at(12, 8, 9))  # only its length changed

    def test_a_resize_can_be_undone_and_going_back_to_the_series_length_clears_it(self) -> None:
        work = make_work()
        editing.place_occurrence(work, at(12, 8, 9), minutes=120)
        editing.restore_occurrence(Skip.objects.get())
        self.assertFalse(Skip.objects.exists())

        editing.place_occurrence(work, at(12, 8, 9), minutes=60)
        editing.place_occurrence(work, at(12, 8, 9), minutes=540)

        self.assertFalse(Skip.objects.exists())

    def test_a_resized_and_moved_occurrence_keeps_both(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 10), duration_minutes=60
        )
        editing.place_occurrence(dentist, at(12, 9, 10), at(12, 10, 15))

        editing.place_occurrence(dentist, at(12, 9, 10), minutes=90)

        shown = next(o for o in make_plan(NOW).occurrences if o.series == dentist)
        self.assertEqual((shown.start, shown.minutes), (at(12, 10, 15), 90))

    def test_a_longer_event_overlaps_what_has_priority_unless_its_start_was_moved(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, priority=1, start=at(12, 9, 10), duration_minutes=60
        )
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=90, start=at(12, 9, 11), duration_minutes=60
        )

        self.assertEqual(editing.place_occurrence(dentist, at(12, 9, 10), minutes=120), ["Gym"])

        shown = next(o for o in make_plan(NOW).occurrences if o.series == dentist)
        self.assertFalse(shown.pinned)
        self.assertEqual(shown.overlaps, ((at(12, 9, 11), at(12, 9, 12), "Gym"),))
        editing.place_occurrence(dentist, at(12, 9, 10), at(12, 9, 10, 30), 120)  # a start you chose does
        moved = next(o for o in make_plan(NOW).occurrences if o.series == dentist)
        self.assertTrue(moved.pinned)

    def test_moving_back_to_its_own_time_is_no_longer_placed_by_hand(self) -> None:
        work = make_work()
        editing.place_occurrence(work, at(12, 8, 9), at(12, 8, 10))
        editing.place_occurrence(work, at(12, 8, 9), minutes=120)

        editing.place_occurrence(work, at(12, 8, 9), at(12, 8, 9))

        shown = next(
            o for o in make_plan(NOW).occurrences if o.series == work and o.start.month == 12 and o.start.day == 8
        )
        self.assertEqual((shown.start, shown.minutes, shown.pinned), (at(12, 8, 9), 120, False))  # the length stays

    def test_resizing_is_checked(self) -> None:
        work = make_work()

        for minutes, message in (
            (3, "The duration must be at least 5 minutes."),
            (2000, "The duration can't be longer than 24 hours."),
            (540, "Nothing changed"),
        ):
            with self.subTest(minutes), self.assertRaisesMessage(PlannerError, message):
                editing.place_occurrence(work, at(12, 8, 9), minutes=minutes)
        with self.assertRaisesMessage(PlannerError, "Blocks of a step are moved individually."):
            editing.place_occurrence(make_chain(1), at(12, 7, 18), minutes=30)

    def test_resizing_a_part_changes_the_steps_work_without_holding_it(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        first, second = Step.objects.filter(series=chain).order_by("position")

        editing.place_part(first.parts.get(), minutes=90)

        first.refresh_from_db()
        part = first.parts.get()
        self.assertEqual(
            (first.duration_minutes, part.start, part.end, part.pinned),
            (90, at(12, 7, 18), at(12, 7, 19, 30), False),
        )
        self.assertEqual(Step.objects.get(pk=second.pk).start, at(12, 7, 19, 30))  # the next step follows the new end

    def test_a_split_step_keeps_its_minimum_part_and_its_finished_work(self) -> None:
        series = make_chain(0, title="Split", opens=None, closes=None)
        step = Step.objects.create(
            series=series, position=1, title="Long", duration_minutes=120, splittable=True, min_part_minutes=30
        )
        StepPart.objects.create(step=step, index=0, start=at(12, 8, 9), end=at(12, 8, 10), done_at=at(12, 8, 10))
        two = StepPart.objects.create(step=step, index=1, start=at(12, 8, 14), end=at(12, 8, 15))

        with self.assertRaisesMessage(PlannerError, "Blocks of this step must be at least 30 minutes."):
            editing.place_part(two, minutes=20)
        editing.place_part(two, minutes=90)

        self.assertEqual(Step.objects.get(pk=step.pk).duration_minutes, 150)

    def test_finished_parts_cannot_be_resized_into_the_future(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        editing.set_done(chain.steps.get(), True, at(12, 7, 18, 30))

        with self.assertRaisesMessage(PlannerError, "in the future"):
            editing.place_part(chain.steps.get().parts.get(), minutes=900)

    def test_the_view_resizes_and_explains_a_refusal(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        part = chain.steps.get().parts.get()
        url = reverse("planner:place")

        self.client.post(url, {"kind": "part", "id": part.pk, "minutes": "90", "next": "/planner/week/"})
        refused = self.client.post(
            url, {"kind": "part", "id": part.pk, "minutes": "2", "next": "/planner/week/"}, follow=True
        )
        garbage = self.client.post(
            url, {"kind": "part", "id": part.pk, "minutes": "soon", "next": "/planner/week/"}, follow=True
        )

        self.assertEqual(chain.steps.get().duration_minutes, 90)
        self.assertContains(refused, "must be at least")
        self.assertContains(garbage, "Enter the duration in minutes.")

    def test_the_view_moves_the_start_and_keeps_the_end(self) -> None:
        make_chain(1)
        gym = make_work(title="Gym", start=at(12, 7, 19), duration_minutes=60)
        replan(NOW)
        part = StepPart.objects.get()
        start, end = at(12, 9, 9), at(12, 9, 11)
        editing.place_part(part, start, 120)
        url, next_page = reverse("planner:place"), "/planner/"

        earlier = {"minutes": "150", "when_0": "2026-12-09", "when_1": "08:30", "next": next_page}
        self.client.post(url, {"kind": "part", "id": part.pk, **earlier})
        part = StepPart.objects.get()
        self.assertEqual((part.start, part.end, part.pinned), (at(12, 9, 8, 30), end, True))
        self.assertEqual(part.step.duration_minutes, 150)

        later = {"minutes": "45", "when_0": "2026-12-08", "when_1": "19:15", "next": next_page}
        occurrence = {"kind": "occurrence", "id": gym.pk, "start": at(12, 8, 19).isoformat()}
        said = self.client.post(url, occurrence | later, follow=True)
        self.assertContains(said, "to 19:15–20:00.")
        change = Skip.objects.get(series=gym, original_start=at(12, 8, 19))
        self.assertEqual((change.moved_to, change.duration_minutes), (at(12, 8, 19, 15), 45))

        refused = self.client.post(url, occurrence | later | {"when_1": "late"}, follow=True)
        self.assertContains(refused, "Enter a date and a start time.")

    def test_only_blocks_you_can_move_get_a_resize_handle(self) -> None:
        make_chain(1)
        replan(NOW)

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertIn('data-kind="part"', page)
        self.assertIn('data-minutes="60"', page)
        self.assertIn(f'action="{reverse("planner:place")}"', page)


class DialogTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def week(self) -> str:
        return self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

    def test_a_movable_block_has_its_time_fields_and_a_part_has_its_step(self) -> None:
        make_chain(2, opens=None, closes=None)
        replan(NOW)

        page = self.week()

        steps = week_steps(page)
        fixes = [step["planned"]["fix"] for step in steps]
        self.assertEqual(len(fixes), 2)
        self.assertTrue(all({"date", "time", "minutes"} <= fix.keys() for fix in fixes))  # it keeps its length
        self.assertIn((1, "Step 1"), [(step["position"], step["title"]) for step in steps])

    def test_only_the_next_part_can_be_finished(self) -> None:
        make_chain(2)
        replan(NOW)

        page = self.week()

        offered = [(step.get("finish", {}).get("label"), step.get("blocked")) for step in week_steps(page)]
        self.assertEqual(offered, [("Complete step", None), (None, "Complete “Step 1” first.")])
        self.assertNotIn("start now", page)

    def test_a_pinned_part_whose_time_is_over_can_still_be_finished(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        part = chain.steps.get().parts.get()
        editing.place_part(part, at(12, 7, 6))  # 06:00-07:00, over by NOW: you worked on it, now tick it

        page = self.week()

        (step,) = week_steps(page)
        self.assertEqual(step["finish"]["url"], f"/planner/parts/{part.pk}/done/")
        self.assertIn("unpin", step["planned"])

    def test_unpin_and_skip_appear_only_where_they_apply(self) -> None:
        chain = make_chain(1, opens=None, closes=None)
        replan(NOW)
        editing.place_part(chain.steps.get().parts.get(), at(12, 9, 19))
        make_work()

        page = self.week()

        panels = dialogs(page).values()
        self.assertEqual(len([step for step in week_steps(page) if "unpin" in step["planned"]]), 1)
        self.assertEqual(len([panel for panel in panels if "skip" in panel]), 5)  # Work's occurrences, not the part

    def test_something_over_has_no_fields(self) -> None:
        Series.objects.create(title="Gone", kind=Series.Kind.SINGLE, start=at(12, 6, 9), duration_minutes=60)

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertFalse([panel for panel in dialogs(page).values() if "move" in panel])


class RescheduleTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.url = reverse("planner:place")

    def test_a_part_gets_its_start_and_end_in_one_change(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        first, second = chain.steps.order_by("position")

        editing.place_part(first.parts.get(), at(12, 7, 18, 15), 105)

        part = first.parts.get()
        self.assertEqual((part.start, part.end, part.pinned), (at(12, 7, 18, 15), at(12, 7, 20), True))
        self.assertEqual(Step.objects.get(pk=first.pk).duration_minutes, 105)
        self.assertEqual(Step.objects.get(pk=second.pk).start, at(12, 7, 20))

    def test_changing_only_the_end_does_not_hold_a_part_but_a_held_one_stays_held(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        first = chain.steps.order_by("position").first()
        assert first is not None

        editing.place_part(first.parts.get(), at(12, 7, 18), 90)
        self.assertFalse(first.parts.get().pinned)
        editing.place_part(first.parts.get(), at(12, 7, 18, 15))
        editing.place_part(first.parts.get(), at(12, 7, 18, 15), 105)

        self.assertTrue(first.parts.get().pinned)

    def test_nothing_changed_and_a_refusal_leave_everything_alone(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        StepPart.objects.filter(step__series=chain, step__position=1).update(pinned=True)
        second = chain.steps.order_by("position").last()
        assert second is not None
        part = second.parts.get()

        with self.assertRaisesMessage(PlannerError, "“Step 1” is fixed until Monday at"):
            editing.place_part(part, at(12, 7, 17), 180)
        with self.assertRaisesMessage(PlannerError, "must be at least"):
            editing.place_part(part, at(12, 9, 19), 2)

        self.assertEqual(Step.objects.get(pk=second.pk).duration_minutes, 60)
        self.assertFalse(StepPart.objects.get(pk=part.pk).pinned)

    def test_an_occurrence_moves_and_resizes_together(self) -> None:
        work = make_work()

        editing.place_occurrence(work, at(12, 8, 9), at(12, 8, 10), 120)

        shown = next(
            o for o in make_plan(NOW).occurrences if o.series == work and o.start.month == 12 and o.start.day == 8
        )
        self.assertEqual((shown.start, shown.end, shown.pinned), (at(12, 8, 10), at(12, 8, 12), True))
        with self.assertRaisesMessage(PlannerError, "Nothing changed"):
            editing.place_occurrence(work, at(12, 8, 9), at(12, 8, 10), 120)

    def test_the_view_reads_times_and_an_end_before_the_start_means_the_next_day(self) -> None:
        sleep = Series.objects.create(
            title="Sleep", kind=Series.Kind.SINGLE, start=at(12, 8, 23, 30), duration_minutes=60
        )

        self.client.post(
            self.url,
            {
                "kind": "occurrence",
                "id": sleep.pk,
                "start": at(12, 8, 23, 30).isoformat(),
                "when_0": "2026-12-08",
                "when_1": "23:00",
                "end": "07:30",
                "next": "/planner/week/",
            },
        )
        bad = self.client.post(
            self.url,
            {"id": sleep.pk, "when_0": "2026-12-08", "when_1": "", "end": "x", "next": "/planner/week/"},
            follow=True,
        )

        shown = next(o for o in make_plan(NOW).occurrences if o.series == sleep)
        self.assertEqual((shown.start, shown.end), (at(12, 8, 23), at(12, 9, 7, 30)))
        self.assertContains(bad, "Enter a date, a start time and an end time.")


class StepOrderTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.chain = make_chain(4)
        replan(NOW)
        self.steps = list(self.chain.steps.order_by("position"))

    def order(self) -> list[str]:
        return [step.title for step in Step.objects.filter(series=self.chain).order_by("position")]

    def test_a_step_moves_and_the_places_stay_dense(self) -> None:
        editing.move_step_to(self.steps[3], 1)

        self.assertEqual(self.order(), ["Step 4", "Step 1", "Step 2", "Step 3"])
        self.assertEqual(
            list(Step.objects.filter(series=self.chain).values_list("position", flat=True).order_by("position")),
            [1, 2, 3, 4],
        )

    def test_the_plan_follows_the_new_order_and_the_step_keeps_what_is_its_own(self) -> None:
        pinned = self.steps[2]
        Step.objects.filter(pk=pinned.pk).update(pinned_not_before=at(12, 9, 18))

        editing.move_step_to(pinned, 1)

        starts = [step.start for step in Step.objects.filter(series=self.chain).order_by("position")]
        self.assertEqual(starts, sorted(s for s in starts if s is not None))  # still in order
        self.assertEqual(Step.objects.get(pk=pinned.pk).pinned_not_before, at(12, 9, 18))
        moved_start = Step.objects.get(pk=pinned.pk).start
        assert moved_start is not None
        self.assertGreaterEqual(moved_start, at(12, 9, 18))

    def test_work_you_started_stays_and_nothing_goes_in_front_of_it(self) -> None:
        editing.set_done(self.steps[0], True, at(12, 7, 18, 30))

        with self.assertRaisesMessage(PlannerError, "already in progress"):
            editing.move_step_to(self.steps[0], 3)
        with self.assertRaisesMessage(
            PlannerError, "Earlier steps are already in progress. Choose position 2 or later."
        ):
            editing.move_step_to(self.steps[2], 1)
        with self.assertRaisesMessage(PlannerError, "This step is already in that position."):
            editing.move_step_to(self.steps[1], 2)
        editing.move_step_to(self.steps[3], 2)

        self.assertEqual(self.order(), ["Step 1", "Step 4", "Step 2", "Step 3"])

    def test_a_step_with_a_finished_part_counts_as_started(self) -> None:
        series = make_chain(0, title="Split", opens=None, closes=None)
        first = Step.objects.create(series=series, position=1, title="A", duration_minutes=120, splittable=True)
        Step.objects.create(series=series, position=2, title="B", duration_minutes=60)
        StepPart.objects.create(step=first, index=0, start=at(12, 7, 9), end=at(12, 7, 10), done_at=at(12, 7, 10))
        StepPart.objects.create(step=first, index=1, start=at(12, 7, 11), end=at(12, 7, 12))

        with self.assertRaisesMessage(PlannerError, "already in progress"):
            editing.move_step_to(first, 2)

    def test_a_new_step_goes_after_a_chosen_step_but_not_in_front_of_started_work(self) -> None:
        from planner.forms import StepForm

        def form(title: str) -> StepForm:
            f = StepForm({"title": title, "duration_minutes": 30, "min_part_minutes": 30})
            self.assertTrue(f.is_valid(), f.errors)
            return f

        editing.add_step(self.chain, form("Inserted"), after=self.steps[0].pk)
        self.assertEqual(self.order(), ["Step 1", "Inserted", "Step 2", "Step 3", "Step 4"])

        editing.add_step(self.chain, form("Last"))
        self.assertEqual(self.order()[-1], "Last")

        editing.set_done(self.steps[0], True, at(12, 7, 18, 30))
        editing.set_done(Step.objects.get(title="Inserted"), True, at(12, 7, 19))
        with self.assertRaisesMessage(PlannerError, "already started later steps"):
            editing.add_step(self.chain, form("Too early"), after=self.steps[0].pk)

    def test_the_view_reorders_by_place_and_by_direction_and_undo_restores_it(self) -> None:
        url = reverse("planner:step_reorder", args=[self.steps[2].pk])

        self.client.post(url, {"to": "1", "next": "/planner/"})
        self.assertEqual(self.order()[0], "Step 3")
        self.client.post(
            reverse("planner:step_reorder", args=[self.steps[2].pk]), {"direction": "down", "next": "/planner/"}
        )
        self.assertEqual(self.order()[:2], ["Step 1", "Step 3"])
        bad = self.client.post(url, {"to": "soon", "next": "/planner/"}, follow=True)
        self.client.post(reverse("planner:undo"), {"next": "/planner/"})

        self.assertContains(bad, "Choose a position in the list.")
        self.assertEqual(self.order()[0], "Step 3")  # the last move is undone, the first remains

    def test_the_series_page_offers_the_grip_and_places_only_where_allowed(self) -> None:
        editing.set_done(self.steps[0], True, at(12, 7, 18, 30))

        page = self.client.get(reverse("planner:series_detail", args=[self.chain.pk])).content.decode()

        self.assertEqual(page.count('class="step-grip"'), 3)  # not on the finished step
        self.assertEqual(page.count("data-reorder="), 3)
        self.assertNotIn('name="after"', page)
