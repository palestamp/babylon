from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Series, Skip, Step, StepPart
from planner.services import editing
from planner.services.editing import PlannerError
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_plan, make_work


class ManualPartTests(FrozenClockMixin, TestCase):
    """What you place by hand stays, whatever its step or priority, until you unmark it."""

    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(3)
        replan(NOW)
        self.first, self.second, self.third = Step.objects.filter(series=self.chain).order_by("position")

    def test_a_part_of_a_later_step_can_be_placed_and_it_stays(self) -> None:
        editing.set_part_time(self.third.parts.get(), at(12, 9, 19))

        replan(NOW)

        part = self.third.parts.get()
        self.assertEqual((part.start, part.committed), (at(12, 9, 19), True))
        self.assertEqual(Step.objects.get(pk=self.first.pk).start, at(12, 7, 18))  # the others plan before it
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 19))

    def test_it_is_refused_before_the_work_in_front_of_it(self) -> None:
        with self.assertRaisesMessage(PlannerError, "Step 2 ends"):
            editing.set_part_time(self.third.parts.get(), at(12, 7, 18))

    def test_unmarking_gives_it_back_to_the_planner(self) -> None:
        editing.set_part_time(self.third.parts.get(), at(12, 9, 19))

        editing.set_part_committed(self.third.parts.get(), False)

        self.assertEqual(self.third.parts.get().start, at(12, 7, 20))
        self.assertFalse(self.third.parts.get().committed)

    def test_a_part_you_placed_beats_an_event_of_higher_priority(self) -> None:
        make_work(priority=90)  # Work on Tuesday 8 December, 09:00-18:00
        overrides = editing.set_part_time(self.first.parts.get(), at(12, 8, 10))

        plan = make_plan(NOW)

        self.assertEqual(overrides, ["Work"])
        work = next(o for o in plan.occurrences if o.start == at(12, 8, 9) and o.series.title == "Work")
        self.assertTrue(work.suppressed)
        self.assertEqual(work.why, "overridden by Driving theory")
        mine = next(o for o in plan.occurrences if o.step == self.first)
        self.assertTrue(mine.manual)
        self.assertEqual(mine.start, at(12, 8, 10))

    def test_finished_work_cannot_be_moved(self) -> None:
        editing.set_done(self.first, True, at(12, 7, 18, 30))

        with self.assertRaisesMessage(PlannerError, "can't be moved"):
            editing.set_part_time(self.first.parts.get(), at(12, 9, 19))

    def test_the_deadline_search_keeps_it(self) -> None:
        editing.set_part_time(self.second.parts.get(), at(12, 9, 19))
        Series.objects.filter(pk=self.chain.pk).update(deadline=at(12, 20))

        replan(NOW)

        self.assertEqual(StepPart.objects.get(step=self.second).start, at(12, 9, 19))

    def test_a_held_part_says_when_the_step_before_it_now_ends_after_it(self) -> None:
        editing.set_part_time(self.second.parts.get(), at(12, 7, 19, 30))
        Step.objects.filter(pk=self.first.pk).update(duration_minutes=240)

        replan(NOW)

        why = make_plan(NOW).placements[self.second.pk].parts[0].why
        self.assertIn("now ends", why)


class ManualOccurrenceTests(FrozenClockMixin, TestCase):
    def test_a_single_event_can_be_moved_and_unmarked(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 10), duration_minutes=60
        )

        editing.move_occurrence(dentist, at(12, 9, 10), at(12, 10, 15))

        moved = next(o for o in make_plan(NOW).occurrences if o.series == dentist)
        self.assertEqual((moved.start, moved.manual), (at(12, 10, 15), True))
        editing.restore_occurrence(Skip.objects.get())
        self.assertEqual(next(o for o in make_plan(NOW).occurrences if o.series == dentist).start, at(12, 9, 10))

    def test_editing_the_start_of_a_single_event_clears_an_old_move(self) -> None:
        from planner.forms import SeriesForm

        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 10), duration_minutes=60
        )
        editing.move_occurrence(dentist, at(12, 9, 10), at(12, 10, 15))
        base = SeriesForm(instance=dentist)
        data = {name: base[name].value() for name in base.fields if name != "start"}
        form = SeriesForm({**data, "start_0": "2026-12-11", "start_1": "08:00"}, instance=dentist)
        self.assertTrue(form.is_valid(), form.errors)

        editing.save_series(form)

        self.assertFalse(Skip.objects.exists())

    def test_a_moved_occurrence_overrides_a_higher_priority_event(self) -> None:
        make_work(priority=10)
        trip = Series.objects.create(
            title="Trip", kind=Series.Kind.SINGLE, priority=90, start=at(12, 10, 10), duration_minutes=120
        )

        editing.move_occurrence(make_work(title="Gym", priority=1, duration_minutes=60), at(12, 7, 9), at(12, 10, 10))

        plan = make_plan(NOW)
        self.assertTrue(next(o for o in plan.occurrences if o.series == trip).suppressed)

    def test_chains_are_not_moved_as_occurrences(self) -> None:
        chain = make_chain(1)

        with self.assertRaisesMessage(PlannerError, "moved one by one"):
            editing.move_occurrence(chain, at(12, 7, 18), at(12, 8, 18))


class ManualPageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

    def test_week_blocks_you_can_move_are_draggable_and_manual_ones_are_marked(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        first = chain.steps.order_by("position").first()
        assert first is not None
        editing.set_part_time(first.parts.get(), at(12, 9, 19))

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertEqual(page.count("data-move="), 2)  # both parts: they are later than NOW
        self.assertIn("week-event manual", page)
        self.assertIn("manually moved", page)

    def test_the_week_can_be_swapped_in_place(self) -> None:
        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertIn('id="week-body"', page)
        self.assertIn('id="messages"', page)

    def test_finished_blocks_are_not_draggable(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        editing.set_done(chain.steps.get(), True, at(12, 7, 18, 30))

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertNotIn("data-move=", page)

    def test_the_move_form_reaches_every_part_of_the_series_page(self) -> None:
        chain = make_chain(3)
        replan(NOW)

        page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        self.assertContains(page, "move to", count=3)

    def test_a_refused_move_is_explained(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        second = chain.steps.order_by("position").last()
        assert second is not None

        response = self.client.post(
            reverse("planner:part_time", args=[second.parts.get().pk]),
            {"when_0": "2026-12-07", "when_1": "17:00"},
            follow=True,
        )

        self.assertContains(response, "Step 1 ends")
        self.assertEqual(second.parts.get().start, at(12, 7, 19))


class ResizeTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

    def test_resizing_one_occurrence_leaves_the_rest_of_the_series(self) -> None:
        work = make_work()  # Mon-Fri 09:00-18:00

        editing.resize_occurrence(work, at(12, 8, 9), 120)

        lengths = {
            o.start.day: o.minutes
            for o in make_plan(NOW).occurrences
            if o.series == work and o.start.month == 12 and o.start.day < 11
        }
        self.assertEqual(lengths[8], 120)
        self.assertEqual({lengths[7], lengths[9]}, {540})
        resized = next(o for o in make_plan(NOW).occurrences if o.series == work and o.start.day == 8)
        self.assertTrue(resized.manual)
        self.assertEqual(resized.start, at(12, 8, 9))  # only its length changed

    def test_a_resize_can_be_undone_and_going_back_to_the_series_length_clears_it(self) -> None:
        work = make_work()
        editing.resize_occurrence(work, at(12, 8, 9), 120)
        editing.restore_occurrence(Skip.objects.get())
        self.assertFalse(Skip.objects.exists())

        editing.resize_occurrence(work, at(12, 8, 9), 60)
        editing.resize_occurrence(work, at(12, 8, 9), 540)

        self.assertFalse(Skip.objects.exists())

    def test_a_resized_and_moved_occurrence_keeps_both(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 10), duration_minutes=60
        )
        editing.move_occurrence(dentist, at(12, 9, 10), at(12, 10, 15))

        editing.resize_occurrence(dentist, at(12, 9, 10), 90)

        shown = next(o for o in make_plan(NOW).occurrences if o.series == dentist)
        self.assertEqual((shown.start, shown.minutes), (at(12, 10, 15), 90))

    def test_a_longer_event_overrides_what_it_now_covers(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, priority=1, start=at(12, 9, 10), duration_minutes=60
        )
        Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, priority=90, start=at(12, 9, 11), duration_minutes=60
        )

        self.assertEqual(editing.resize_occurrence(dentist, at(12, 9, 10), 120), ["Gym"])

    def test_resizing_is_checked(self) -> None:
        work = make_work()

        for minutes, message in ((3, "shorter than"), (2000, "longer than a day"), (540, "already has")):
            with self.subTest(minutes), self.assertRaisesMessage(PlannerError, message):
                editing.resize_occurrence(work, at(12, 8, 9), minutes)
        with self.assertRaisesMessage(PlannerError, "one by one"):
            editing.resize_occurrence(make_chain(1), at(12, 7, 18), 30)

    def test_resizing_a_part_changes_the_steps_work_and_holds_its_start(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        first, second = Step.objects.filter(series=chain).order_by("position")

        editing.resize_part(first.parts.get(), 90)

        first.refresh_from_db()
        part = first.parts.get()
        self.assertEqual(
            (first.duration_minutes, part.start, part.end, part.committed), (90, at(12, 7, 18), at(12, 7, 19, 30), True)
        )
        self.assertEqual(Step.objects.get(pk=second.pk).start, at(12, 7, 19, 30))  # the next step follows the new end

    def test_a_split_step_keeps_its_minimum_part_and_its_finished_work(self) -> None:
        series = make_chain(0, title="Split", window_start=None, window_end=None)
        step = Step.objects.create(
            series=series, position=1, title="Long", duration_minutes=120, splittable=True, min_part_minutes=30
        )
        StepPart.objects.create(step=step, index=0, start=at(12, 8, 9), end=at(12, 8, 10), done_at=at(12, 8, 10))
        two = StepPart.objects.create(step=step, index=1, start=at(12, 8, 14), end=at(12, 8, 15))

        with self.assertRaisesMessage(PlannerError, "shorter than 30"):
            editing.resize_part(two, 20)
        editing.resize_part(two, 90)

        self.assertEqual(Step.objects.get(pk=step.pk).duration_minutes, 150)

    def test_finished_parts_cannot_be_resized(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        editing.set_done(chain.steps.get(), True, at(12, 7, 18, 30))

        with self.assertRaisesMessage(PlannerError, "can't be moved"):
            editing.resize_part(chain.steps.get().parts.get(), 90)

    def test_the_view_resizes_and_explains_a_refusal(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        part = chain.steps.get().parts.get()
        url = reverse("planner:resize")

        self.client.post(url, {"kind": "part", "id": part.pk, "minutes": "90", "next": "/planner/week/"})
        refused = self.client.post(
            url, {"kind": "part", "id": part.pk, "minutes": "2", "next": "/planner/week/"}, follow=True
        )
        garbage = self.client.post(
            url, {"kind": "part", "id": part.pk, "minutes": "soon", "next": "/planner/week/"}, follow=True
        )

        self.assertEqual(chain.steps.get().duration_minutes, 90)
        self.assertContains(refused, "shorter than")
        self.assertContains(garbage, "not a length")

    def test_only_blocks_you_can_move_get_a_resize_handle(self) -> None:
        make_chain(1)
        replan(NOW)

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertIn('data-kind="part"', page)
        self.assertIn('data-minutes="60"', page)
        self.assertIn("data-resize-url", page)


class DialogTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

    def week(self) -> str:
        return self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

    def test_a_movable_block_has_when_and_length_and_a_part_has_its_step(self) -> None:
        make_chain(2)
        replan(NOW)

        page = self.week()

        self.assertEqual(page.count("<h4>When</h4>"), 2)
        self.assertEqual(page.count("<h4>Length</h4>"), 2)
        self.assertIn('class="modal-sub">1. Step 1', page)
        self.assertIn("1 h</p>", page)  # the length in words

    def test_only_the_next_part_can_be_finished_or_started(self) -> None:
        make_chain(2)
        replan(NOW)

        page = self.week()

        self.assertEqual(page.count('name="done" value="1"'), 1)
        self.assertEqual(page.count("start now"), 1)

    def test_unmark_and_skip_appear_only_where_they_apply(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        editing.set_part_time(chain.steps.get().parts.get(), at(12, 9, 19))
        make_work()

        page = self.week()

        self.assertIn(">unmark</button>", page)
        self.assertEqual(page.count("skip this one"), 5)  # Work's five occurrences, not the chain part

    def test_something_over_has_no_fields(self) -> None:
        Series.objects.create(title="Gone", kind=Series.Kind.SINGLE, start=at(12, 6, 9), duration_minutes=60)

        page = self.client.get(reverse("planner:week"), {"start": "2026-12-07"}).content.decode()

        self.assertNotIn("<h4>When</h4>", page)
