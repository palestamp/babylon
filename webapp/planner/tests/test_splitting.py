from datetime import time, timedelta
from typing import Any

from django.test import TestCase

from planner.models import Series, Step, StepPart
from planner.rules import golden
from planner.services import editing
from planner.services.editing import PlannerError
from planner.services.scheduler import replan, stored_problem
from planner.solver import solve

from .helpers import NOW, FrozenClockMixin, at, fresh, intervals, make_chain, make_plan, plan


def blocker(start: Any, end: Any) -> Series:
    """Something of higher priority that takes the time from `start` to `end`."""
    minutes = int((end - start).total_seconds() // 60)
    return Series.objects.create(
        title="Busy", kind=Series.Kind.SINGLE, priority=90, start=start, duration_minutes=minutes
    )


def evenings(steps: int = 0, **fields: Any) -> Series:
    """Tuesday and Thursday 19:00-20:00: two free hours in a week, never more than one in a row."""
    values: dict[str, Any] = {
        "allowed_weekdays": "13",
        "opens": time(19),
        "closes": time(20),
    }
    return make_chain(steps, **{**values, **fields})


def add_step(chain: Series, minutes: int, position: int | None = None, **fields: Any) -> Step:
    position = position or chain.steps.count() + 1
    return Step.objects.create(
        series=chain, position=position, title=f"Step {position}", duration_minutes=minutes, **fields
    )


def parts(step: Step) -> list[tuple[Any, Any]]:
    return [(p.start, p.end) for p in StepPart.objects.filter(step=step).order_by("index")]


# what it shows, what is busy between 18:00 and 22:00, the shortest part (None: may not be split), where the two hours go
SPLITS: list[tuple[str, str, int | None, str]] = [
    ("in one piece when a slot is free right away", "", 30, "7 18:00-20:00"),
    ("split when that finishes sooner", "7 19:00-20:00", 30, "7 18:00-19:00, 7 20:00-21:00"),
    ("may not be split: waits for a whole slot", "7 19:00-20:00", None, "7 20:00-22:00"),
    # the 20-minute gap is skipped; 100 minutes are free but 90 are taken so that a 30-minute piece is left
    ("no part under the minimum", "7 18:20-19:00, 7 20:40-22:00", 30, "7 19:00-20:30, 8 18:00-18:30"),
    ("no remainder under the minimum", "7 19:30-20:00, 7 21:00-22:00", 45, "7 18:00-19:15, 7 20:00-20:45"),
]


class SplitPlacementTests(TestCase):
    def test_a_two_hour_step_fills_two_one_hour_gaps(self) -> None:
        chain = evenings()
        step = add_step(chain, 120, splittable=True)

        replan(NOW)

        step.refresh_from_db()
        self.assertEqual(parts(step), [(at(12, 8, 19), at(12, 8, 20)), (at(12, 10, 19), at(12, 10, 20))])
        self.assertEqual((step.start, step.end, step.unplaceable), (at(12, 8, 19), at(12, 10, 20), False))
        labels = [(o.part, o.parts) for o in make_plan(NOW).occurrences if o.step == step]
        self.assertEqual(labels, [(1, 2), (2, 2)])

    def test_a_step_that_may_not_be_split_has_no_room_there(self) -> None:
        chain = evenings()
        step = add_step(chain, 120)
        after = add_step(chain, 30)

        replan(NOW)

        step.refresh_from_db()
        after.refresh_from_db()
        self.assertEqual((step.unplaceable, step.start, parts(step)), (True, None, []))
        self.assertTrue(after.unplaceable)  # nothing runs ahead of a step that cannot be placed
        self.assertEqual([s.pk for s in make_plan(NOW).unplaceable], [step.pk, after.pk])

    def test_where_a_two_hour_step_goes(self) -> None:
        for name, busy, shortest, expected in SPLITS:
            with fresh(self, name):
                for start, end in intervals(busy):
                    blocker(start, end)
                step = add_step(make_chain(0), 120, splittable=bool(shortest), min_part_minutes=shortest or 30)

                replan(NOW)

                self.assertEqual(parts(step), intervals(expected))

    def test_parts_never_overlap_what_is_already_taken(self) -> None:
        blocker(at(12, 8, 19), at(12, 8, 19, 30))  # half of Tuesday's hour
        step = add_step(evenings(), 120, splittable=True)

        replan(NOW)

        self.assertEqual(parts(step), intervals("8 19:30-20:00, 10 19:00-20:00, 15 19:00-19:30"))

    def test_the_next_step_follows_the_last_part(self) -> None:
        chain = evenings()
        add_step(chain, 120, splittable=True)
        second = add_step(chain, 30)

        replan(NOW)

        self.assertEqual(parts(second), [(at(12, 15, 19), at(12, 15, 19, 30))])  # Thursday's hour is gone

    def test_a_step_is_cut_into_as_many_parts_as_it_takes(self) -> None:
        chain = make_chain(0, opens=time(19), closes=time(19, 30))  # a 30-minute gap every day
        step = add_step(chain, 30 * 12, splittable=True)

        replan(NOW)

        self.assertEqual(len(parts(step)), 12)

    def test_replanning_twice_changes_nothing(self) -> None:
        chain = evenings()
        add_step(chain, 120, splittable=True)

        self.assertEqual(len(replan(NOW)), 1)
        self.assertEqual(replan(NOW), [])

    def test_part_rows_are_reused_so_their_calendar_ids_survive(self) -> None:
        chain = evenings()
        step = add_step(chain, 120, splittable=True)
        replan(NOW)
        first, second = StepPart.objects.filter(step=step).order_by("index")
        StepPart.objects.filter(pk=first.pk).update(google_event_id="evt-1")
        StepPart.objects.filter(pk=second.pk).update(google_event_id="evt-2")

        Step.objects.filter(pk=step.pk).update(pinned_not_before=at(12, 15, 12))  # next week
        replan(NOW)
        self.assertEqual(
            list(StepPart.objects.filter(step=step).order_by("index").values_list("google_event_id", flat=True)),
            ["evt-1", "evt-2"],
        )
        self.assertEqual(parts(step), [(at(12, 15, 19), at(12, 15, 20)), (at(12, 17, 19), at(12, 17, 20))])

        Step.objects.filter(pk=step.pk).update(duration_minutes=60)  # now one part is enough
        replan(NOW)
        self.assertEqual(list(StepPart.objects.filter(step=step).values_list("google_event_id", flat=True)), ["evt-1"])

        Step.objects.filter(pk=step.pk).update(duration_minutes=120)  # and two again
        replan(NOW)
        self.assertEqual(StepPart.objects.filter(step=step).count(), 2)


class SplitProgressTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.chain = evenings()
        self.step = add_step(self.chain, 120, splittable=True)
        self.after = add_step(self.chain, 60)
        replan(NOW)
        self.first, self.second = StepPart.objects.filter(step=self.step).order_by("index")

    def test_finished_parts_stay_and_only_the_rest_is_placed_again(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        # Thursday's part is missed: nobody marks it, and it is Friday
        replan(at(12, 11, 9))

        self.assertEqual(parts(self.step), [(at(12, 8, 19), at(12, 8, 20)), (at(12, 15, 19), at(12, 15, 20))])
        self.assertEqual(parts(self.after), [(at(12, 17, 19), at(12, 17, 20))])

    def test_parts_are_finished_in_order(self) -> None:
        with self.assertRaisesMessage(PlannerError, "Complete block 1 first."):
            editing.set_part_done(self.second, True, at(12, 8, 20))

    def test_the_last_part_finishes_the_step(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        self.step.refresh_from_db()
        self.assertIsNone(self.step.done_at)

        editing.set_part_done(self.second, True, at(12, 10, 20))

        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

    def test_a_part_finished_ahead_of_plan_pulls_the_rest_forward(self) -> None:
        before = parts(self.after)

        editing.set_part_done(self.first, True, at(12, 7, 8, 7))  # done on Monday morning instead of Tuesday evening

        self.first.refresh_from_db()
        self.assertEqual((self.first.start, self.first.end), (at(12, 7, 7, 7), at(12, 7, 8, 7)))  # it ended when ticked
        self.assertEqual(parts(self.step)[1], (at(12, 8, 19), at(12, 8, 20)))  # the second part moved up too
        self.assertNotEqual(parts(self.after), before)

    def test_only_the_latest_finished_part_can_be_reopened(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        editing.set_part_done(self.second, True, at(12, 10, 20))

        with self.assertRaisesMessage(PlannerError, "Only the most recently completed block can be reopened."):
            editing.set_part_done(self.first, False)
        editing.set_part_done(self.second, False)

        self.step.refresh_from_db()
        self.assertIsNone(self.step.done_at)
        self.assertIsNone(StepPart.objects.get(pk=self.second.pk).done_at)

    def test_a_part_cannot_be_reopened_once_a_later_step_has_progressed(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))
        editing.set_part_done(self.second, True, at(12, 10, 20))
        editing.set_done(self.after, True, at(12, 15, 20))

        with self.assertRaisesMessage(PlannerError, "Only the most recently completed step can be reopened."):
            editing.set_part_done(self.second, False)

    def test_parts_of_a_later_step_wait_for_the_earlier_steps(self) -> None:
        other = add_step(self.chain, 120, splittable=True)
        replan(NOW)
        part = StepPart.objects.filter(step=other).first()
        assert part is not None

        with self.assertRaisesMessage(PlannerError, "Complete “Step 1” first."):
            editing.set_part_done(part, True, NOW)

    def test_finishing_the_whole_step_keeps_parts_that_are_over_and_collapses_the_rest(self) -> None:
        editing.set_part_done(self.first, True, at(12, 8, 20))

        editing.set_done(self.step, True, at(12, 9, 8, 3))  # Wednesday: the Thursday part is still ahead

        done = [
            (p.start, p.end, p.done_at is not None) for p in StepPart.objects.filter(step=self.step).order_by("index")
        ]
        self.assertEqual(done, [(at(12, 8, 19), at(12, 8, 20), True), (at(12, 9, 7, 3), at(12, 9, 8, 3), True)])
        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

    def test_reopening_a_whole_step_places_its_last_part_again(self) -> None:
        editing.set_done(self.step, True, at(12, 11, 9))  # both parts have passed
        self.assertEqual(self.step.parts.filter(done_at__isnull=False).count(), 2)

        editing.set_done(self.step, False, at(12, 11, 9))

        self.assertEqual(self.step.parts.filter(done_at__isnull=False).count(), 1)
        self.assertEqual(parts(self.step)[1], (at(12, 15, 19), at(12, 15, 20)))


class PartlyDoneTests(FrozenClockMixin, TestCase):
    """Two hours from Monday 07:00, and an hour of another step after them."""

    def setUp(self) -> None:
        super().setUp()
        self.chain = make_chain(0, opens=time(7))
        self.step = add_step(self.chain, 120)
        self.after = add_step(self.chain, 60)
        replan(NOW)
        self.part = StepPart.objects.get(step=self.step)

    def progress(self) -> list[tuple[Any, Any, bool]]:
        stored = StepPart.objects.filter(step=self.step).order_by("index")
        return [(p.start, p.end, p.done_at is not None) for p in stored]

    def test_the_finished_time_is_history_and_the_rest_waits(self) -> None:
        start = editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))

        self.assertEqual(start, at(12, 7, 9))
        self.assertEqual(self.progress(), [(at(12, 7, 7), at(12, 7, 8), True), (at(12, 7, 9), at(12, 7, 10), False)])
        self.step.refresh_from_db()
        self.assertEqual((self.step.duration_minutes, self.step.done_at), (120, None))
        self.assertEqual(parts(self.after), [(at(12, 7, 10), at(12, 7, 11))])

    def test_the_plan_that_results_keeps_the_rules(self) -> None:
        editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))

        problem = stored_problem(at(12, 7, 8))

        self.assertEqual(golden.check(problem, solve(problem)).broken, set())

    def test_when_the_rest_may_continue(self) -> None:
        for resume, expected in [("hour", at(12, 7, 9)), ("two_hours", at(12, 7, 10)), ("tomorrow", at(12, 8, 7))]:
            with fresh(self, resume):
                self.assertEqual(editing.set_part_partly_done(self.part, 60, resume, at(12, 7, 8)), expected)

    def test_the_rest_says_that_it_waits(self) -> None:
        editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))

        rest = make_plan(at(12, 7, 8)).placements[self.step.pk].parts[1]

        self.assertEqual(rest.why, "You chose to resume at 09:00.")

    def test_putting_the_rest_before_its_wait_lifts_the_wait(self) -> None:
        for name, start, kept in [("earlier", at(12, 7, 8, 30), False), ("later", at(12, 7, 12), True)]:
            with fresh(self, name):
                editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))
                rest = StepPart.objects.get(step=self.step, done_at__isnull=True)

                editing.place_part(rest, start)

                self.step.refresh_from_db()
                self.assertEqual(self.step.pinned_not_before is not None, kept)

    def test_clearing_the_wait_leaves_what_you_pinned(self) -> None:
        editing.move_step(self.step, at(12, 7, 9))
        part = StepPart.objects.get(step=self.step)
        editing.place_part(part, at(12, 7, 12))
        self.step.refresh_from_db()

        editing.move_step(self.step, None)

        part.refresh_from_db()
        self.assertEqual((part.start, part.pinned), (at(12, 7, 12), True))

    def test_the_rest_right_away(self) -> None:
        editing.move_step(self.step, at(12, 9, 12))  # an older wish to wait is lifted
        part = StepPart.objects.get(step=self.step)

        self.assertEqual(editing.set_part_partly_done(part, 60, "now", at(12, 7, 8)), at(12, 7, 8))
        self.step.refresh_from_db()
        self.assertIsNone(self.step.pinned_not_before)

    def test_a_later_not_before_is_kept(self) -> None:
        editing.move_step(self.step, at(12, 9, 12))
        part = StepPart.objects.get(step=self.step)

        self.assertEqual(editing.set_part_partly_done(part, 60, "hour", at(12, 7, 8)), at(12, 9, 12))

    def test_work_ahead_of_plan_ended_when_ticked(self) -> None:
        editing.set_part_partly_done(self.part, 30, "hour", at(12, 7, 6, 50))

        self.assertEqual(self.progress()[0], (at(12, 7, 6, 20), at(12, 7, 6, 50), True))

    def test_a_part_that_is_over_keeps_its_start(self) -> None:
        editing.set_part_partly_done(self.part, 45, "hour", at(12, 7, 15))

        self.assertEqual(
            self.progress(), [(at(12, 7, 7), at(12, 7, 7, 45), True), (at(12, 7, 16), at(12, 7, 17, 15), False)]
        )

    def test_a_pinned_part_is_unpinned_and_the_rest_is_never_lost(self) -> None:
        StepPart.objects.filter(pk=self.part.pk).update(pinned=True)
        Step.objects.filter(pk=self.step.pk).update(duration_minutes=60)  # pinned: longer than its step

        editing.set_part_partly_done(self.part, 90, "hour", at(12, 7, 9))

        self.step.refresh_from_db()
        self.assertEqual(self.step.duration_minutes, 120)
        self.assertEqual([done for _, _, done in self.progress()], [True, False])
        self.assertFalse(self.step.parts.filter(pinned=True).exists())

    def test_the_rest_finishes_the_step_and_reopening_merges(self) -> None:
        editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))
        rest = StepPart.objects.get(step=self.step, done_at__isnull=True)

        editing.set_part_done(rest, True, at(12, 7, 10))
        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

        editing.set_part_done(rest, False, at(12, 7, 10))
        editing.set_part_done(StepPart.objects.get(pk=self.part.pk), False, at(12, 7, 10))
        self.assertEqual([done for _, _, done in self.progress()], [False])

    def test_the_finished_time_can_be_moved_back_to_yesterday(self) -> None:
        editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))

        editing.place_part(self.part, at(12, 6, 15))

        self.assertEqual(self.progress()[0], (at(12, 6, 15), at(12, 6, 16), True))
        moved = StepPart.objects.get(pk=self.part.pk)
        self.assertEqual((moved.done_at, moved.pinned), (at(12, 6, 16), False))

    def test_correcting_how_long_it_took_changes_the_rest(self) -> None:
        editing.set_part_partly_done(self.part, 60, "hour", at(12, 7, 8))

        editing.place_part(self.part, at(12, 6, 15), 90)

        self.assertEqual(
            [end - start for start, end, _ in self.progress()], [timedelta(minutes=90), timedelta(minutes=30)]
        )
        with self.assertRaisesMessage(PlannerError, "This leaves no work remaining in the step."):
            editing.place_part(self.part, minutes=120)

    def test_a_finished_step_moved_back_was_done_then(self) -> None:
        editing.set_done(self.step, True, at(12, 7, 8))

        editing.place_part(StepPart.objects.get(step=self.step), at(12, 6, 10), 150)

        self.step.refresh_from_db()
        self.assertEqual((self.step.done_at, self.step.duration_minutes), (at(12, 6, 12, 30), 150))

    def test_finished_work_stays_in_the_past_and_in_order(self) -> None:
        editing.set_done(self.step, True, at(12, 7, 6))
        editing.set_done(self.after, True, at(12, 7, 6, 45))
        earlier, later = StepPart.objects.get(step=self.step), StepPart.objects.get(step=self.after)
        cases = [
            (earlier, at(12, 7, 6), "in the future"),
            (earlier, at(12, 7, 5), "comes after this block"),  # would end 07:00, the later one 06:45
            (later, at(12, 6, 10), "Correct its time first"),
        ]
        for part, start, message in cases:
            with self.subTest(message), self.assertRaisesMessage(PlannerError, message):
                editing.place_part(part, start)

        editing.place_part(earlier, at(12, 6, 10))  # the earlier one first, then the later one
        editing.place_part(later, at(12, 6, 14))

    def test_what_is_refused(self) -> None:
        later = StepPart.objects.get(step=self.after)
        cases = [
            (self.part, 0, "hour", "Enter a number from 5 to 115 minutes."),
            (self.part, 116, "hour", "Enter a number from 5 to 115 minutes."),
            (self.part, 120, "hour", "Enter a number from 5 to 115 minutes."),
            (self.part, 60, "", "Choose when"),
            (later, 30, "hour", "Complete “Step 1” first."),
        ]
        for part, minutes, resume, message in cases:
            with self.subTest(minutes), self.assertRaisesMessage(PlannerError, message):
                editing.set_part_partly_done(part, minutes, resume, at(12, 7, 8))
        self.assertEqual(self.progress(), [(at(12, 7, 7), at(12, 7, 9), False)])

    def test_a_splittable_step_waits_with_all_its_rest(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(splittable=True)

        editing.set_part_partly_done(self.part, 30, "tomorrow", at(12, 7, 8))

        self.assertEqual(
            self.progress(), [(at(12, 7, 7, 30), at(12, 7, 8), True), (at(12, 8, 7), at(12, 8, 8, 30), False)]
        )


class HorizonTests(FrozenClockMixin, TestCase):
    def test_a_split_step_that_cannot_finish_within_the_horizon_is_unplaceable(self) -> None:
        chain = evenings()  # two free hours in a week
        step = Step.objects.create(series=chain, position=1, title="Big", duration_minutes=300, splittable=True)

        result = plan([chain], [step], [], NOW, horizon=timedelta(days=7))

        self.assertTrue(result.placements[step.pk].unplaceable)
